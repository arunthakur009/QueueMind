"""Deterministic keyword and pattern rules for complaint intelligence."""

import re
from dataclasses import dataclass

from queuemind.enums import CaseCategory, RiskType


@dataclass(frozen=True)
class PatternRule:
    """Compiled regex rule with a human-readable matched label."""

    pattern: re.Pattern[str]
    label: str


def _r(regex: str, label: str) -> PatternRule:
    return PatternRule(pattern=re.compile(regex, re.IGNORECASE), label=label)


# ---------------------------------------------------------------------------
# Safety hazard rules (trigger P0_CRITICAL override)
# ---------------------------------------------------------------------------
SAFETY_RISK_RULES: dict[RiskType, tuple[PatternRule, ...]] = {
    RiskType.ELECTRICAL_HAZARD: (
        _r(r"\bspark(?:ing|s)?\b", "sparking"),
        _r(r"\bshort[\s-]?circuit\b", "short circuit"),
        _r(r"\belectric(?:al)?\s+shock\b", "electric shock"),
        _r(r"\belectrocut(?:ed|ion)\b", "electrocution"),
        _r(r"\blive\s+wire\b", "live wire"),
        _r(r"\bbijli\s+ka\s+jhatka\b", "bijli ka jhatka"),
        _r(r"\bcurrent\s+lag\b", "current lag"),
    ),
    RiskType.FIRE_HAZARD: (
        _r(r"\bburning\s+smell\b", "burning smell"),
        _r(r"\bsmok(?:e|ing)\b", "smoke"),
        _r(r"\bcaught\s+fire\b|\bon\s+fire\b|\bfire\b|\bflames?\b", "fire"),
        _r(r"\boverheat(?:ing|ed)?\b", "overheating"),
        _r(r"\bmelt(?:ed|ing)\b", "melting"),
        _r(r"\bjalne\s+ki\s+(?:badboo|smell)\b", "jalne ki badboo"),
        _r(r"\bdhua\b|\baag\s+lag(?:i|ne)?\b", "dhua/aag (Hinglish smoke/fire)"),
    ),
    RiskType.PHYSICAL_INJURY: (
        _r(r"\binjur(?:y|ed|ies)\b", "physical injury"),
        _r(r"\bhurt\b|\bbleeding\b|\bhospital\b", "physical harm"),
        _r(r"\bburned\s+(?:my|hand|finger|skin)\b", "burn injury"),
    ),
    RiskType.PRODUCT_SAFETY: (
        _r(r"\bunsafe\b", "safety concern"),
        _r(r"\bdangerous\b|\bhazard\b", "dangerous hazard"),
        _r(r"\bexplod(?:e|ed|ing)\b|\bexplosion\b|\bblast\b", "explosion risk"),
    ),
}

# Co-occurring safety check phrases escalate to PRODUCT_SAFETY only when paired with a hazard;
# standalone occurrences trigger human investigation without an automatic P0 emergency override.
CONTEXTUAL_SAFETY_CHECK_RULES: tuple[PatternRule, ...] = (
    _r(r"\bsafe\s+to\s+use\b|\bis\s+it\s+safe\b", "safety verification question"),
)

POTENTIAL_SAFETY_INVESTIGATION_RULES: tuple[PatternRule, ...] = (
    _r(
        r"\b(?:unusual|strange|weird|abnormal)\s+(?:noise|noises|sound|sounds|vibration|rattl(?:e|ing)|hum(?:ming)?|buzz(?:ing)?)\b",
        "unusual mechanical noise",
    ),
    _r(r"\bsafe\s+to\s+use\b|\bis\s+it\s+safe\b", "safety verification question"),
)

VULNERABILITY_CONTEXT_RULES: tuple[PatternRule, ...] = (
    _r(
        r"\bsmall\s+kids\b|\bchildren\b|\bkids\b|\bchild\b|\bbaby\b|\binfant\b|\btoddler\b|\bnewborn\b",
        "children in household",
    ),
    _r(
        r"\belderly\b|\bsenior\s+citizen\b|\baged\s+parents\b|\bold\s+parents\b",
        "elderly in household",
    ),
    _r(
        r"\bdisab(?:led|ility)\b|\bwheelchair\b|\bvisually\s+impaired\b|\bpregnant\b",
        "accessibility or medical vulnerability",
    ),
)

INTENT_WITHDRAWAL_RULES: tuple[PatternRule, ...] = (
    _r(
        r"\b(?:do\s+not|don't|dont|please\s+do\s+not|no\s+longer\s+(?:want|need)\s+to)\s+cancel\b",
        "cancellation withdrawn",
    ),
    _r(r"\bkeep\s+(?:the|my)\s+order\b|\bignore\s+(?:the\s+)?cancellation\b", "keep order"),
    _r(r"\b(?:withdrew|withdraw)\s+(?:the\s+)?(?:cancellation|refund)\b", "request withdrawn"),
    _r(r"\bdo\s+not\s+(?:refund|issue\s+(?:a\s+)?refund)\b|\bdon't\s+refund\b", "refund withdrawn"),
)

CONFLICTING_INTENT_RULES: tuple[PatternRule, ...] = (
    _r(
        r"\breplacement\s+instead\s+of\s+(?:a\s+)?refund\b"
        r"|\brefund\s+or\s+replacement\b"
        r"|\breplacement\b.*\b(?:instead\s+of|or|versus|vs\.?|not)\b.*\brefund\b"
        r"|\brefund\b.*\b(?:instead|actually|or)\b.*\breplacement\b",
        "conflicting resolution preference",
    ),
    _r(r"\bnot\s+sure\s+whether\s+to\s+cancel\b|\bwait,\s+hold\s+on\b", "ambiguous instruction"),
)

# ---------------------------------------------------------------------------
# Legal rules (formal legal exposure triggers P1_HIGH override)
# ---------------------------------------------------------------------------
FORMAL_LEGAL_RULES: tuple[PatternRule, ...] = (
    _r(r"\blegal\s+notice\b", "legal notice"),
    _r(r"\blaw\s+firm\b", "law firm"),
    _r(r"\bon\s+behalf\s+of\s+our\s+client\b", "on behalf of our client"),
    _r(r"\bcourt\s+notice\b|\bconsumer\s+court\b|\bsummons\b", "court notice"),
    _r(r"\blegal\s+action\b|\blitigation\b|\bfile\s+a\s+case\b", "legal action"),
    _r(r"\bsue\s+(?:you|the\s+company)\b|\bsuing\b", "litigation threat"),
)

CASUAL_LEGAL_RULES: tuple[PatternRule, ...] = (
    _r(r"\blawyer\b|\badvocate\b|\battorney\b", "lawyer mention"),
)

# ---------------------------------------------------------------------------
# Fraud / staff misconduct rules (trigger P1_HIGH override)
# ---------------------------------------------------------------------------
FRAUD_RULES: tuple[PatternRule, ...] = (
    _r(r"\bextra\s+cash\b", "extra cash requested"),
    _r(r"\basked\s+(?:me\s+)?for\b.*\bcash\b", "cash demanded by staff"),
    _r(r"\bdemanded\s+(?:extra\s+)?(?:cash|money)\b", "cash demanded"),
    _r(r"\bbrib(?:e|ery)\b|\bunder\s+the\s+table\b", "bribery allegation"),
    _r(r"\bunofficial\b.*\b(?:charge|fee|cash|money|payment)\b", "unofficial charge"),
    _r(r"\b(?:is\s+this\s+official|official\s*\?\?)\b", "questioning official charge"),
    _r(r"\bextra\s+money\b.*\b(?:fitting|installation|technician)\b", "extra installation fee"),
    _r(r"\bfor\s+fitting\b.*\b(?:official|cash|extra)\b", "fitting cash allegation"),
    _r(r"\bpaise\s+maang\b|\brishwat\b", "unauthorised cash demand (Hinglish)"),
)

# ---------------------------------------------------------------------------
# Category classification rules
# ---------------------------------------------------------------------------
CATEGORY_RULES: dict[CaseCategory, tuple[PatternRule, ...]] = {
    CaseCategory.PRODUCT_SAFETY: (
        *SAFETY_RISK_RULES[RiskType.ELECTRICAL_HAZARD],
        *SAFETY_RISK_RULES[RiskType.FIRE_HAZARD],
        *SAFETY_RISK_RULES[RiskType.PHYSICAL_INJURY],
        *SAFETY_RISK_RULES[RiskType.PRODUCT_SAFETY],
    ),
    CaseCategory.LEGAL: FORMAL_LEGAL_RULES,
    CaseCategory.FRAUD: FRAUD_RULES,
    CaseCategory.CANCELLATION: (
        _r(r"\bcancel\s+(?:the|my)?\s*order\b", "cancel order"),
        _r(r"\bcancellation\b", "cancellation"),
        _r(r"\border\s+cancel(?:\s+(?:kar|karna|kardo|karo))?\b", "order cancel"),
    ),
    CaseCategory.REFUND: (
        _r(r"\brefund\b", "refund"),
        _r(r"\bmoney\s+back\b|\breimburs(?:e|ement)\b", "money back"),
        _r(
            r"\bpaise\s+wapas\b|\bpaise\s+(?:abhi\s+tak\s+)?nahi\s+aaye\b",
            "paise wapas (Hinglish)",
        ),
        _r(r"\bamount\s+(?:not\s+)?credited\b", "refund credit"),
    ),
    CaseCategory.DELIVERY: (
        _r(r"\bnot\s+delivered\b|\bstill\s+not\s+delivered\b|\bundelivered\b", "not delivered"),
        _r(r"\bdelivery\s+delay\b|\blate\s+delivery\b|\bdelayed\s+delivery\b", "delivery delay"),
        _r(
            r"\b(?:delivery|order|package|shipment|parcel)(?:\s+#?[A-Za-z0-9-]+)?\s+(?:is|was|has\s+been|looks|seems|arrived|delivered)?\s*(?:\d+\s+(?:day|days|week|weeks|hour|hours)\s+)?late\b",
            "delivery late",
        ),
        _r(
            r"\b(?:delayed|overdue)\b.*\b(?:order|delivery|package|shipment|parcel)\b|\b(?:order|delivery|package|shipment|parcel)\b.*\b(?:delayed|overdue)\b",
            "order delayed",
        ),
        _r(
            r"\b(?:order|package|parcel|delivery)\s+(?:never\s+arrived|has\s+not\s+arrived|hasn't\s+arrived|did\s+not\s+arrive|didn't\s+arrive)\b",
            "package never arrived",
        ),
        _r(
            r"\b(?:shipping|delivery|courier|tracking)\s+(?:issue|problem|delay|delayed|stuck|stopped\s+updating|not\s+updating)\b",
            "shipping/tracking issue",
        ),
        _r(
            r"\b(?:not|still\s+not|yet\s+to\s+be|hasn't|has\s+not)\s+dispatch(?:ed)?\b|\bdispatch\s+delay(?:ed)?\b|\bdelay\s+in\s+dispatch\b",
            "dispatch delay",
        ),
        _r(
            r"\b(?:taking\s+\d+\s+(?:day|days|week|weeks)|still\s+waiting)\b.*\b(?:shipping|delivery|order|dispatch|parcel)\b|\b(?:shipping|delivery|order|dispatch|parcel)\b.*\b(?:taking\s+\d+\s+(?:day|days|week|weeks)|still\s+waiting)\b",
            "extended wait for shipping/delivery",
        ),
        _r(
            r"\b(?:order|parcel|delivery|samaan)\b.*\b(?:abhi\s+tak\s+nahi\s+aaya|nahi\s+mila|late\s+hai|delay\s+hai|kab\s+aayega)\b",
            "delivery delay (Hinglish)",
        ),
        _r(
            r"\b(?:delivery\s+(?:update|status)|when\s+will\s+(?:my\s+|the\s+)?(?:order|delivery|package|parcel)\s+arrive|where\s+is\s+(?:my\s+)?order|(?:deliver|ship)\s+(?:my\s+|the\s+)?order)\b",
            "delivery request",
        ),
    ),
    CaseCategory.PRODUCT_DEFECT: (
        _r(r"\bstopped\s+(?:working|in\s+\d+)\b", "stopped working"),
        _r(r"\bdefective\b|\bfaulty\b|\bmalfunction(?:ing)?\b", "defective product"),
        _r(r"\bbroken\b|\bdamaged\b|\btoot\s+gaya\b|\btuta\s+hua\b", "broken/damaged"),
        _r(
            r"\bnot\s+working\b|\bkaam\s+nahi\s+kar\s+raha\b|\bkaam\s+band\b|\bkharab\b",
            "not working",
        ),
        _r(
            r"\b(?:unusual|strange|weird|abnormal)\s+(?:noise|noises|sound|sounds|vibration|rattl(?:e|ing))\b",
            "unusual noise defect",
        ),
    ),
    CaseCategory.INSTALLATION: (
        _r(r"\binstallation\b|\binstaller\b|\bfitting\b|\btechnician\b", "installation"),
    ),
}

SIMPLE_TROUBLESHOOTING_RULES: tuple[PatternRule, ...] = (
    _r(
        r"\bremote\b.*\bbatter(?:y|ies)\b|\bbatter(?:y|ies)\b.*\bremote\b|\bbattery\s+daali\b",
        "remote/battery",
    ),
    _r(r"\bhow\s+to\s+(?:use|setup|pair|reset)\b", "usage/setup help"),
    _r(r"\btroubleshoot\b|\buser\s+manual\b", "troubleshooting"),
)

SENTIMENT_RULES: tuple[PatternRule, ...] = (
    _r(r"\bworst\s+brand\b|\bworst\s+service\b|\bpathetic\b|\bhorrible\b", "strong anger"),
    _r(r"\bnever\s+buying\s+again\b|\buseless\b|\bdisgusted\b", "frustration"),
    _r(r"!{2,}", "multiple exclamation marks"),
    _r(r"[😡🤬😠💢]", "angry emoji"),
)


_GENERIC_NEVER_ARRIVED = _r(r"\bnever\s+arrived\b", "delivery delay")
_FINANCIAL_ARRIVAL_CONTEXT = re.compile(
    r"\b(?:refund|money|amount|bank|account|upi|card|wallet|credit(?:ed)?)\b",
    re.IGNORECASE,
)
_PHYSICAL_DELIVERY_CONTEXT = re.compile(
    r"\b(?:package|parcel|courier|shipment|delivery|delivered)\b",
    re.IGNORECASE,
)


def find_matches(text: str, rules: tuple[PatternRule, ...]) -> list[str]:
    """Return deduplicated labels for all rules matching the given text."""
    if not text:
        return []
    seen: list[str] = []
    for rule in rules:
        if rule.pattern.search(text) and rule.label not in seen:
            seen.append(rule.label)
    return seen


def find_category_matches(text: str, category: CaseCategory) -> list[str]:
    """Context-aware category matching separating delivery vs refund delays and negated intent."""
    matches = find_matches(text, CATEGORY_RULES.get(category, ()))
    if category == CaseCategory.CANCELLATION and matches:
        if find_matches(text, INTENT_WITHDRAWAL_RULES):
            return []
    if category == CaseCategory.REFUND and matches:
        if _has_negated_refund_only(text):
            return []
    if category == CaseCategory.DELIVERY and text:
        if _GENERIC_NEVER_ARRIVED.pattern.search(text):
            has_financial_ctx = bool(_FINANCIAL_ARRIVAL_CONTEXT.search(text))
            has_physical_ctx = bool(_PHYSICAL_DELIVERY_CONTEXT.search(text))
            if (not has_financial_ctx or has_physical_ctx) and (
                _GENERIC_NEVER_ARRIVED.label not in matches
            ):
                matches.append(_GENERIC_NEVER_ARRIVED.label)
    return matches


_AFFIRMATIVE_REFUND = re.compile(
    r"\b(?:refund\s+me|want\s+(?:a\s+)?refund|need\s+(?:a\s+)?refund|refund\s+(?:is\s+)?(?:pending|not\s+received|hasn't\s+arrived|has\s+not\s+arrived|never\s+arrived)|kindly\s+refund)\b",
    re.IGNORECASE,
)
_NEGATED_REFUND = re.compile(
    r"\b(?:do\s+not|don't|dont|no\s+need\s+to|no\s+longer\s+need)\s+(?:process\s+|issue\s+|send\s+|give\s+)?(?:a\s+)?refund\b",
    re.IGNORECASE,
)


def _has_negated_refund_only(text: str) -> bool:
    return bool(_NEGATED_REFUND.search(text)) and not bool(_AFFIRMATIVE_REFUND.search(text))
