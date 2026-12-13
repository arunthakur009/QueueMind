"""Run the deterministic intelligence benchmark and print baseline & regression metrics.

Usage:
    python -m scripts.run_benchmark
"""

import json
from dataclasses import asdict
from typing import Any

from queuemind.benchmarks.evaluator import BenchmarkMetrics, evaluate_scenarios
from queuemind.benchmarks.phase4_regressions import PHASE4_REGRESSION_SCENARIOS
from queuemind.benchmarks.synthetic_dataset import SYNTHETIC_SCENARIOS


def _serialize_metrics(metrics: BenchmarkMetrics) -> dict[str, Any]:
    return {
        "total_cases": metrics.total_cases,
        "category_accuracy": metrics.category_accuracy,
        "category_correct": metrics.category_correct,
        "priority_accuracy": metrics.priority_accuracy,
        "priority_correct": metrics.priority_correct,
        "safety_risk_recall": metrics.safety_recall,
        "legal_risk_recall": metrics.legal_recall,
        "fraud_risk_recall": metrics.fraud_recall,
        "escalation_accuracy": metrics.escalation_accuracy,
        "per_category_metrics": metrics.per_category_metrics,
        "category_confusion_matrix": metrics.category_confusion,
        "priority_confusion_matrix": metrics.priority_confusion,
        "category_mismatches": metrics.category_mismatches,
        "priority_mismatches": metrics.priority_mismatches,
        "false_positives": metrics.false_positives,
        "false_negatives": metrics.false_negatives,
    }


def main() -> None:
    baseline = evaluate_scenarios(SYNTHETIC_SCENARIOS)
    regressions = evaluate_scenarios(PHASE4_REGRESSION_SCENARIOS)
    combined = evaluate_scenarios(SYNTHETIC_SCENARIOS + PHASE4_REGRESSION_SCENARIOS)
    payload = {
        "phase3_baseline_32": _serialize_metrics(baseline),
        "phase4_regressions": _serialize_metrics(regressions),
        "combined_synthetic": _serialize_metrics(combined),
    }
    _ = asdict  # keep helper export-clean if extended later
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
