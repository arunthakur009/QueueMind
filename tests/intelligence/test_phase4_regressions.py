"""Phase 4 intelligence engine regression tests & fixed 39-scenario baseline verification."""

from queuemind.benchmarks.evaluator import evaluate_scenarios
from queuemind.benchmarks.phase4_regressions import PHASE4_REGRESSION_SCENARIOS
from queuemind.benchmarks.synthetic_dataset import SYNTHETIC_SCENARIOS
from queuemind.enums import CaseCategory, Priority, RiskType


def test_phase3_32_synthetic_baseline_reaches_full_accuracy_without_label_edits() -> None:
    metrics = evaluate_scenarios(SYNTHETIC_SCENARIOS)
    assert metrics.total_cases == 32
    assert metrics.category_accuracy == 1.0
    assert metrics.priority_accuracy == 1.0
    assert metrics.safety_recall == 1.0
    assert metrics.legal_recall == 1.0
    assert metrics.fraud_recall == 1.0
    assert metrics.escalation_accuracy == 1.0
    assert metrics.false_positives == []
    assert metrics.false_negatives == []

    by_ref = {o.case_reference: o for o in metrics.outcomes}
    # Explicitly verify the 3 formerly failing Phase 3 scenarios
    assert by_ref["SYNTH-0032"].predicted_category == CaseCategory.DELIVERY
    assert by_ref["SYNTH-0032"].predicted_priority == Priority.P3_NORMAL
    assert RiskType.DELIVERY_DELAY in by_ref["SYNTH-0032"].predicted_risks

    assert by_ref["SYNTH-0016"].predicted_category == CaseCategory.CANCELLATION
    assert RiskType.DELIVERY_DELAY not in by_ref["SYNTH-0016"].predicted_risks

    assert by_ref["SYNTH-0017"].predicted_category == CaseCategory.REFUND
    assert RiskType.DELIVERY_DELAY not in by_ref["SYNTH-0017"].predicted_risks

    assert by_ref["SYNTH-0020"].predicted_category == CaseCategory.DELIVERY
    assert RiskType.DELIVERY_DELAY in by_ref["SYNTH-0020"].predicted_risks


def test_phase4_regression_and_hinglish_scenarios() -> None:
    metrics = evaluate_scenarios(PHASE4_REGRESSION_SCENARIOS)
    assert metrics.total_cases == 8
    assert metrics.category_accuracy == 1.0
    assert metrics.priority_accuracy == 1.0
    assert metrics.safety_recall == 1.0
    assert metrics.false_positives == []
    assert metrics.false_negatives == []
