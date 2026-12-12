"""Deterministic intelligence benchmark evaluator and confusion matrix reporter."""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from queuemind.benchmarks.synthetic_dataset import SYNTHETIC_SCENARIOS, SyntheticScenario
from queuemind.enums import CaseCategory, Priority, RiskType
from queuemind.intelligence.classifier import classify_complaint
from queuemind.intelligence.decision_explainer import build_explanation
from queuemind.intelligence.priority_engine import calculate_priority
from queuemind.intelligence.risk_detector import detect_risks

SAFETY_RISKS = frozenset(
    {
        RiskType.ELECTRICAL_HAZARD,
        RiskType.FIRE_HAZARD,
        RiskType.PHYSICAL_INJURY,
        RiskType.PRODUCT_SAFETY,
    }
)


@dataclass
class ScenarioOutcome:
    """Per-scenario comparison between expected labels and deterministic engine output."""

    case_reference: str
    scenario_tag: str
    expected_category: CaseCategory
    predicted_category: CaseCategory
    expected_priority: Priority
    predicted_priority: Priority
    expected_risks: tuple[RiskType, ...]
    predicted_risks: tuple[RiskType, ...]
    expected_escalation: bool
    predicted_escalation: bool
    category_correct: bool
    priority_correct: bool
    false_positive_risks: tuple[RiskType, ...]
    false_negative_risks: tuple[RiskType, ...]
    notes: str


@dataclass
class BenchmarkMetrics:
    """Aggregated deterministic intelligence benchmark metrics."""

    total_cases: int
    category_correct: int
    priority_correct: int
    category_accuracy: float
    priority_accuracy: float
    safety_recall: float
    legal_recall: float
    fraud_recall: float
    escalation_accuracy: float
    per_category_metrics: dict[str, dict[str, float | int]] = field(default_factory=dict)
    category_confusion: dict[str, dict[str, int]] = field(default_factory=dict)
    priority_confusion: dict[str, dict[str, int]] = field(default_factory=dict)
    false_positives: list[dict[str, Any]] = field(default_factory=list)
    false_negatives: list[dict[str, Any]] = field(default_factory=list)
    category_mismatches: list[dict[str, str]] = field(default_factory=list)
    priority_mismatches: list[dict[str, str]] = field(default_factory=list)
    outcomes: list[ScenarioOutcome] = field(default_factory=list)


def _compute_group_recall(
    outcomes: list[ScenarioOutcome],
    target_risks: frozenset[RiskType],
) -> float:
    expected_positive = [
        o for o in outcomes if any(r in target_risks for r in o.expected_risks)
    ]
    if not expected_positive:
        return 1.0
    true_positive = sum(
        1 for o in expected_positive if any(r in target_risks for r in o.predicted_risks)
    )
    return round(true_positive / len(expected_positive), 4)


def evaluate_scenarios(
    scenarios: tuple[SyntheticScenario, ...] = SYNTHETIC_SCENARIOS,
) -> BenchmarkMetrics:
    """Run the deterministic Python intelligence engine on all scenarios and score results."""
    outcomes: list[ScenarioOutcome] = []
    cat_confusion: dict[str, Counter[str]] = {}
    prio_confusion: dict[str, Counter[str]] = {}
    false_positives: list[dict[str, Any]] = []
    false_negatives: list[dict[str, Any]] = []
    cat_mismatches: list[dict[str, str]] = []
    prio_mismatches: list[dict[str, str]] = []

    for sc in scenarios:
        classification = classify_complaint(sc.messages)
        risk_result = detect_risks(
            sc.messages,
            case_order_reference=sc.order_reference,
            case_customer_id="synth-cust" if sc.has_verified_customer else None,
        )
        decision = calculate_priority(
            risk_result,
            classification.category,
            message_count=len(sc.messages),
        )
        assessed = build_explanation(classification, risk_result, decision)

        exp_set = set(sc.expected_risks)
        pred_set = set(assessed.risk_types)
        fp_risks = tuple(sorted(pred_set - exp_set, key=lambda r: r.value))
        fn_risks = tuple(sorted(exp_set - pred_set, key=lambda r: r.value))

        cat_ok = assessed.category == sc.expected_category
        prio_ok = assessed.priority == sc.expected_priority

        cat_confusion.setdefault(sc.expected_category.value, Counter())[
            assessed.category.value
        ] += 1
        prio_confusion.setdefault(sc.expected_priority.value, Counter())[
            assessed.priority.value
        ] += 1

        if not cat_ok:
            cat_mismatches.append(
                {
                    "case_reference": sc.case_reference,
                    "scenario_tag": sc.scenario_tag,
                    "expected": sc.expected_category.value,
                    "predicted": assessed.category.value,
                }
            )
        if not prio_ok:
            prio_mismatches.append(
                {
                    "case_reference": sc.case_reference,
                    "scenario_tag": sc.scenario_tag,
                    "expected": sc.expected_priority.value,
                    "predicted": assessed.priority.value,
                }
            )
        if fp_risks:
            false_positives.append(
                {
                    "case_reference": sc.case_reference,
                    "scenario_tag": sc.scenario_tag,
                    "risks": [r.value for r in fp_risks],
                }
            )
        if fn_risks:
            false_negatives.append(
                {
                    "case_reference": sc.case_reference,
                    "scenario_tag": sc.scenario_tag,
                    "risks": [r.value for r in fn_risks],
                }
            )

        outcomes.append(
            ScenarioOutcome(
                case_reference=sc.case_reference,
                scenario_tag=sc.scenario_tag,
                expected_category=sc.expected_category,
                predicted_category=assessed.category,
                expected_priority=sc.expected_priority,
                predicted_priority=assessed.priority,
                expected_risks=sc.expected_risks,
                predicted_risks=tuple(assessed.risk_types),
                expected_escalation=sc.expected_escalation,
                predicted_escalation=assessed.requires_human_review,
                category_correct=cat_ok,
                priority_correct=prio_ok,
                false_positive_risks=fp_risks,
                false_negative_risks=fn_risks,
                notes=sc.notes,
            )
        )

    total = len(outcomes)
    cat_correct = sum(1 for o in outcomes if o.category_correct)
    prio_correct = sum(1 for o in outcomes if o.priority_correct)
    esc_correct = sum(
        1 for o in outcomes if o.expected_escalation == o.predicted_escalation
    )

    per_category_metrics: dict[str, dict[str, float | int]] = {}
    all_cats = sorted(
        {o.expected_category.value for o in outcomes}
        | {o.predicted_category.value for o in outcomes}
    )
    for cat in all_cats:
        tp = sum(
            1
            for o in outcomes
            if o.expected_category.value == cat and o.predicted_category.value == cat
        )
        fp = sum(
            1
            for o in outcomes
            if o.expected_category.value != cat and o.predicted_category.value == cat
        )
        fn = sum(
            1
            for o in outcomes
            if o.expected_category.value == cat and o.predicted_category.value != cat
        )
        precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
        recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0
        per_category_metrics[cat] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
        }

    return BenchmarkMetrics(
        total_cases=total,
        category_correct=cat_correct,
        priority_correct=prio_correct,
        category_accuracy=round(cat_correct / total, 4) if total else 0.0,
        priority_accuracy=round(prio_correct / total, 4) if total else 0.0,
        safety_recall=_compute_group_recall(outcomes, SAFETY_RISKS),
        legal_recall=_compute_group_recall(outcomes, frozenset({RiskType.LEGAL_EXPOSURE})),
        fraud_recall=_compute_group_recall(outcomes, frozenset({RiskType.SUSPECTED_FRAUD})),
        escalation_accuracy=round(esc_correct / total, 4) if total else 0.0,
        per_category_metrics=per_category_metrics,
        category_confusion={k: dict(v) for k, v in sorted(cat_confusion.items())},
        priority_confusion={k: dict(v) for k, v in sorted(prio_confusion.items())},
        false_positives=false_positives,
        false_negatives=false_negatives,
        category_mismatches=cat_mismatches,
        priority_mismatches=prio_mismatches,
        outcomes=outcomes,
    )
