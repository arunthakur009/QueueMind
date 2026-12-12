"""Thread-safe in-process metrics registry and database queue telemetry."""

import math
from collections import Counter, deque
from threading import Lock
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from queuemind.db.models import Approval, Case
from queuemind.enums import ApprovalStatus, CaseStatus, Priority


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 3)
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return round(sorted_values[low], 3)
    weight = rank - low
    return round(sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight, 3)


class MetricsRegistry:
    """Collects HTTP request metrics, latencies, errors, and agent failure counters."""

    def __init__(self, *, max_samples: int = 2048) -> None:
        self._lock = Lock()
        self._max_samples = max_samples
        self.reset()

    def reset(self) -> None:
        """Reset all in-memory counters and latency buffers."""
        with self._lock:
            self._request_count = 0
            self._error_count = 0
            self._client_error_count = 0
            self._agent_failure_count = 0
            self._by_route: Counter[str] = Counter()
            self._by_status: Counter[str] = Counter()
            self._latencies_ms: deque[float] = deque(maxlen=self._max_samples)

    def record_request(
        self, *, method: str, path: str, status_code: int, duration_ms: float
    ) -> None:
        """Record an HTTP request outcome and latency sample."""
        with self._lock:
            self._request_count += 1
            self._by_route[f"{method.upper()} {path}"] += 1
            self._by_status[str(status_code)] += 1
            self._latencies_ms.append(max(0.0, float(duration_ms)))
            if status_code >= 500:
                self._error_count += 1
            elif status_code >= 400:
                self._client_error_count += 1

    def record_agent_failure(self) -> None:
        """Increment counter for reported agent or tool execution failures."""
        with self._lock:
            self._agent_failure_count += 1

    def snapshot(
        self,
        session: Session | None = None,
        *,
        tenant_id: UUID | None = None,
    ) -> dict[str, Any]:
        """Return combined HTTP latency/error metrics and live queue statistics."""
        with self._lock:
            samples = sorted(self._latencies_ms)
            request_count = self._request_count
            error_count = self._error_count
            client_error_count = self._client_error_count
            agent_failure_count = self._agent_failure_count
            by_route = dict(self._by_route)
            by_status = dict(self._by_status)

        error_rate = round(error_count / request_count, 4) if request_count else 0.0
        latency = {
            "sample_count": len(samples),
            "p50_ms": _percentile(samples, 50.0),
            "p95_ms": _percentile(samples, 95.0),
            "max_ms": round(samples[-1], 3) if samples else 0.0,
        }

        queue_metrics: dict[str, Any] = {
            "queue_size": 0,
            "cases_by_priority": {p.value: 0 for p in Priority},
            "pending_approvals": 0,
        }
        if session is not None:
            open_statuses = (
                CaseStatus.NEW,
                CaseStatus.TRIAGED,
                CaseStatus.ASSIGNED,
                CaseStatus.IN_PROGRESS,
                CaseStatus.AWAITING_CUSTOMER,
                CaseStatus.AWAITING_APPROVAL,
                CaseStatus.ESCALATED,
            )
            queue_stmt = select(func.count(Case.id)).where(Case.status.in_(open_statuses))
            prio_stmt = select(Case.priority, func.count(Case.id)).group_by(Case.priority)
            pending_stmt = select(func.count(Approval.id)).where(
                Approval.status == ApprovalStatus.PENDING
            )
            if tenant_id is not None:
                queue_stmt = queue_stmt.where(Case.tenant_id == tenant_id)
                prio_stmt = prio_stmt.where(Case.tenant_id == tenant_id)
                pending_stmt = pending_stmt.where(Approval.tenant_id == tenant_id)

            queue_metrics["queue_size"] = int(session.scalar(queue_stmt) or 0)
            for priority, count in session.execute(prio_stmt).all():
                key = priority.value if hasattr(priority, "value") else str(priority)
                queue_metrics["cases_by_priority"][key] = int(count)
            queue_metrics["pending_approvals"] = int(session.scalar(pending_stmt) or 0)

        return {
            "requests_total": request_count,
            "server_errors_total": error_count,
            "client_errors_total": client_error_count,
            "error_rate": error_rate,
            "agent_execution_failures_total": agent_failure_count,
            "latency_ms": latency,
            "requests_by_route": by_route,
            "requests_by_status": by_status,
            **queue_metrics,
        }


metrics_registry = MetricsRegistry()
