"""Run the deterministic intelligence benchmark and print metrics + confusion matrices.

Usage:
    python -m scripts.run_benchmark
"""

import json

from queuemind.benchmarks.evaluator import evaluate_scenarios


def main() -> None:
    metrics = evaluate_scenarios()
    payload = {
        "total_synthetic_cases": metrics.total_cases,
        "category_accuracy": metrics.category_accuracy,
        "category_correct": metrics.category_correct,
        "priority_accuracy": metrics.priority_accuracy,
        "priority_correct": metrics.priority_correct,
        "safety_risk_recall": metrics.safety_recall,
        "legal_risk_recall": metrics.legal_recall,
        "fraud_risk_recall": metrics.fraud_recall,
        "escalation_accuracy": metrics.escalation_accuracy,
        "category_confusion_matrix": metrics.category_confusion,
        "priority_confusion_matrix": metrics.priority_confusion,
        "category_mismatches": metrics.category_mismatches,
        "priority_mismatches": metrics.priority_mismatches,
        "false_positives": metrics.false_positives,
        "false_negatives": metrics.false_negatives,
    }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
