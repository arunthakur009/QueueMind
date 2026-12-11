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
        _r(r"\bdhua\b", "dhua (smoke)"),
    ),
    RiskType.PHYSICAL_INJURY: (
        _r(r"\binjur(?:y|ed|ies)\b", "physical injury"),
        _r(r"\bhurt\b|\bbleeding\b|\bhospital\b", "physical harm"),
        _r(r"\bburned\s+(?:my|hand|finger|skin)\b", "burn injury"),
    ),
    RiskType.PRODUCT_SAFETY: (
        _r(r"\bsafe\s+to\s+use\b|\bis\s+it\s+safe\b|\bunsafe\b", "safety concern"),
        _r(r"\bdangerous\b|\bhazard\b", "dangerous hazard"),
        _r(r"\bexplod(?:e|ed|ing)\b|\bexplosion\b|\bblast\b", "explosion risk"),
    ),
}

VULNERABILITY_CONTEXT_RULES: tuple[PatternRule, ...] = (
    _r(r"\bsmall\s+kids\b|\bchildren\b|\bbaby\b|\binfant\b|\btoddler\b", "children at home"),
    _r(r"\belderly\b|\bsenior\s+citizen\b", "elderly at home"),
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
        _r(r"\border\s+cancel\b", "order cancel"),
    ),
    CaseCategory.REFUND: (
        _r(r"\brefund\b", "refund"),
        _r(r"\bmoney\s+back\b|\breimburs(?:e|ement)\b", "money back"),
        _r(r"\bpaise\s+wapas\b", "paise wapas (Hinglish)"),
        _r(r"\bamount\s+(?:not\s+)?credited\b", "refund credit"),
    ),
    CaseCategory.DELIVERY: (
        _r(r"\bnot\s+delivered\b|\bstill\s+not\s+delivered\b", "not delivered"),
        _r(r"\bnever\s+arrived\b|\bdelivery\s+delay\b|\blate\s+delivery\b", "delivery delay"),
        _r(r"\bdelayed\b.*\border\b|\border\b.*\bdelayed\b", "order delayed"),
        _r(r"\bshipping\b|\btracking\b|\bdispatch(?:ed)?\b", "shipping/tracking"),
    ),
    CaseCategory.PRODUCT_DEFECT: (
        _r(r"\bstopped\s+(?:working|in\s+\d+)\b", "stopped working"),
        _r(r"\bdefective\b|\bfaulty\b|\bmalfunction(?:ing)?\b", "defective product"),
        _r(r"\bbroken\b|\bdamaged\b", "broken/damaged"),
        _r(r"\bnot\s+working\b|\bkaam\s+nahi\s+kar\s+raha\b|\bkharab\b", "not working"),
    ),
    CaseCategory.INSTALLATION: (
        _r(r"\binstallation\b|\binstaller\b|\bfitting\b|\btechnician\b", "installation"),
    ),
}

SIMPLE_TROUBLESHOOTING_RULES: tuple[PatternRule, ...] = (
    _r(r"\bremote\b.*\bbattery\b|\bbattery\b.*\bremote\b|\bbattery\s+daali\b", "remote/battery"),
    _r(r"\bhow\s+to\s+(?:use|setup|pair|reset)\b", "usage/setup help"),
    _r(r"\btroubleshoot\b|\buser\s+manual\b", "troubleshooting"),
)

SENTIMENT_RULES: tuple[PatternRule, ...] = (
    _r(r"\bworst\s+brand\b|\bworst\s+service\b|\bpathetic\b|\bhorrible\b", "strong anger"),
    _r(r"\bnever\s+buying\s+again\b|\buseless\b|\bdisgusted\b", "frustration"),
    _r(r"!{2,}", "multiple exclamation marks"),
    _r(r"[😡🤬😠💢]", "angry emoji"),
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
