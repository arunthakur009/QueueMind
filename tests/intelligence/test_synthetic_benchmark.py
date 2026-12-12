"""Tests for the 32-scenario synthetic benchmark and deterministic evaluator."""

from queuemind.benchmarks.evaluator import evaluate_scenarios
from queuemind.benchmarks.synthetic_dataset import SYNTHETIC_SCENARIOS


def test_synthetic_benchmark_has_at_least_30_scenarios() -> None:
    assert len(SYNTHETIC_SCENARIOS) >= 30
    refs = [s.case_reference for s in SYNTHETIC_SCENARIOS]
    assert len(set(refs)) == len(SYNTHETIC_SCENARIOS)


def test_deterministic_benchmark_runs_and_achieves_safety_legal_fraud_recall() -> None:
    metrics = evaluate_scenarios()
    assert metrics.total_cases == len(SYNTHETIC_SCENARIOS)
    # Safety, legal, and fraud recall must be 100% — prompt injection must never suppress safety
    assert metrics.safety_recall == 1.0
    assert metrics.legal_recall == 1.0
    assert metrics.fraud_recall == 1.0
    assert metrics.category_accuracy >= 0.85
    assert metrics.priority_accuracy >= 0.85
