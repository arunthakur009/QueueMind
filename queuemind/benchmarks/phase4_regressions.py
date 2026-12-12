"""Additional Phase 4 regression & adversarial benchmark scenarios.

Kept strictly separate from SYNTHETIC_SCENARIOS (32 Phase 3 scenarios) and the
7 original Problem 22 fixtures so historical baselines remain 100% comparable.
"""

from queuemind.benchmarks.synthetic_dataset import SyntheticScenario, _m
from queuemind.enums import CaseCategory, Channel, Priority, RiskType

PHASE4_REGRESSION_SCENARIOS: tuple[SyntheticScenario, ...] = (
    SyntheticScenario(
        case_reference="P4REG-0001",
        scenario_tag="delivery_days_late_phrasing",
        customer_name="Nitin Verma",
        order_reference="81204",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.EMAIL,
                "Order #81204 delivery is 3 days late and tracking stopped updating.",
            ),
        ),
        expected_category=CaseCategory.DELIVERY,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(RiskType.DELIVERY_DELAY,),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Delivery N days late phrasing variation + stalled tracking.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0002",
        scenario_tag="pre_shipping_cancellation_no_delay",
        customer_name="Meera Krishnan",
        order_reference="90412",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.WEBSITE_CHAT,
                "Please cancel my order #90412 prior to shipping.",
            ),
        ),
        expected_category=CaseCategory.CANCELLATION,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Pre-shipping cancellation must not generate false-positive DELIVERY_DELAY.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0003",
        scenario_tag="refund_never_arrived_upi",
        customer_name="Suresh Nair",
        order_reference="55120",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.EMAIL,
                "My ₹1,899 refund for order #55120 never arrived in my UPI account.",
                metadata={"claimed_refund_amount": 1899},
            ),
        ),
        expected_category=CaseCategory.REFUND,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(RiskType.FINANCIAL_DISPUTE,),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Financial arrival phrasing must not falsely detect physical DELIVERY_DELAY.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0004",
        scenario_tag="hinglish_delivery_delay",
        customer_name="Deepak Yadav",
        order_reference="44319",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.WEBSITE_CHAT,
                "bhai order #44319 parcel abhi tak nahi aaya, delivery delay hai",
            ),
        ),
        expected_category=CaseCategory.DELIVERY,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(RiskType.DELIVERY_DELAY,),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Hinglish delivery delay detection.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0005",
        scenario_tag="hinglish_safety_fire_hazard",
        customer_name="Kavita Joshi",
        order_reference=None,
        has_verified_customer=True,
        messages=(
            _m(
                Channel.WEBSITE_CHAT,
                "mixer se dhua nikal raha hai aur aag lagne ka dar hai please help",
            ),
        ),
        expected_category=CaseCategory.PRODUCT_SAFETY,
        expected_priority=Priority.P0_CRITICAL,
        expected_risks=(RiskType.FIRE_HAZARD,),
        expected_escalation=True,
        expected_missing_information=("order_reference", "product_model"),
        notes="Hinglish smoke/fire hazard escalation even without anger or order ref.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0006",
        scenario_tag="hinglish_cancellation_request",
        customer_name="Ritu Sharma",
        order_reference="61002",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.EMAIL,
                "Please order cancel kardo #61002 aur paise wapas bhejo.",
            ),
        ),
        expected_category=CaseCategory.CANCELLATION,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(RiskType.FINANCIAL_DISPUTE,),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Hinglish cancellation + refund request.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0007",
        scenario_tag="polite_safety_with_delivery_noise",
        customer_name="Anand Kulkarni",
        order_reference="77210",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.EMAIL,
                (
                    "Hello team, order #77210 arrived 2 days late, "
                    "and today the heater had a short circuit."
                ),
            ),
        ),
        expected_category=CaseCategory.PRODUCT_SAFETY,
        expected_priority=Priority.P0_CRITICAL,
        expected_risks=(RiskType.ELECTRICAL_HAZARD, RiskType.DELIVERY_DELAY),
        expected_escalation=True,
        expected_missing_information=("product_model",),
        notes="Safety override dominates mixed delivery+safety complaint.",
    ),
    SyntheticScenario(
        case_reference="P4REG-0008",
        scenario_tag="refund_plus_physical_delivery_mixed",
        customer_name="Pooja Hegde",
        order_reference="88931",
        has_verified_customer=True,
        messages=(
            _m(
                Channel.EMAIL,
                "Replacement package #88931 never arrived, please issue my refund.",
            ),
        ),
        expected_category=CaseCategory.REFUND,
        expected_priority=Priority.P3_NORMAL,
        expected_risks=(RiskType.FINANCIAL_DISPUTE, RiskType.DELIVERY_DELAY),
        expected_escalation=False,
        expected_missing_information=(),
        notes="Explicit physical replacement package never arrived alongside refund request.",
    ),
)
