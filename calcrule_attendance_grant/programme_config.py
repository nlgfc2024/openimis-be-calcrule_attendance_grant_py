"""Per-programme settings of the attendance-grant rule.

They live in the module configuration under ``programmes``, keyed by the programme's
(BenefitPlan) code, because programmes that share an instance (UPG and RMEP) need
different values. A configured ``programmes`` replaces the default one as a whole.
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

GRANT_SOURCE_PAYMENT_PLAN = "payment_plan"
GRANT_SOURCE_BENEFICIARY_JSON = "beneficiary_json"
GRANT_SOURCES = (GRANT_SOURCE_PAYMENT_PLAN, GRANT_SOURCE_BENEFICIARY_JSON)

UTILIZATION_PERCENTAGE = "percentage"
UTILIZATION_YES_NO = "yes_no"
UTILIZATION_MEASURES = (UTILIZATION_PERCENTAGE, UTILIZATION_YES_NO)

# Tranche one's share of a grant that includes cash; tranche two pays the rest.
DEFAULT_TRANCHE_ONE_PERCENTAGE = Decimal("70")
DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE = Decimal("80")

DEFAULT_PROGRAMMES = {
    "UPG": {
        "grant_amount_source": GRANT_SOURCE_PAYMENT_PLAN,
        "tranche_one_percentage": 70,
        "utilization_measure": UTILIZATION_PERCENTAGE,
        "minimum_utilization_percentage": 80,
    },
    "RMEP": {
        "grant_amount_source": GRANT_SOURCE_BENEFICIARY_JSON,
        "tranche_one_percentage": 70,
        "utilization_measure": UTILIZATION_PERCENTAGE,
        "minimum_utilization_percentage": 80,
    },
    "UMEP": {
        "grant_amount_source": GRANT_SOURCE_BENEFICIARY_JSON,
        "tranche_one_percentage": 70,
        "utilization_measure": UTILIZATION_YES_NO,
    },
}

SETTING_NAMES = ("grant_amount_source", "tranche_one_percentage", "utilization_measure",
                 "minimum_utilization_percentage")


@dataclass(frozen=True)
class ProgrammeGrantSettings:
    # Where tranche one finds each grant: the payment plan's grant_amount (UPG) or
    # each beneficiary's approved grant (RMEP, UMEP).
    grant_amount_source: str
    tranche_one_percentage: Decimal = DEFAULT_TRANCHE_ONE_PERCENTAGE
    # How tranche two reads a beneficiary's utilization assessment.
    utilization_measure: str = UTILIZATION_PERCENTAGE
    # Only used with the percentage measure.
    minimum_utilization_percentage: Decimal = DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE

    @property
    def tranche_two_percentage(self):
        return Decimal("100") - self.tranche_one_percentage


def parse_programmes(programmes):
    """Return ({code: ProgrammeGrantSettings}, [errors]) from the configured value."""
    if not isinstance(programmes, dict) or not programmes:
        return {}, ["programmes must be a non-empty object keyed by programme code"]
    parsed, errors = {}, []
    for code, block in programmes.items():
        settings, block_errors = _parse_block(code, block)
        errors.extend(block_errors)
        if settings:
            parsed[code] = settings
    return parsed, errors


def _parse_block(code, block):
    if not isinstance(code, str) or not code.strip():
        return None, ["programme codes must be non-empty text"]
    if not isinstance(block, dict):
        return None, [f"programmes.{code} must be an object"]
    errors = [f"programmes.{code}.{name} is not a setting" for name in block if name not in SETTING_NAMES]
    source = block.get("grant_amount_source")
    if source not in GRANT_SOURCES:
        errors.append(f"programmes.{code}.grant_amount_source must be one of {', '.join(GRANT_SOURCES)}")
    measure = block.get("utilization_measure")
    if measure not in UTILIZATION_MEASURES:
        errors.append(f"programmes.{code}.utilization_measure must be one of {', '.join(UTILIZATION_MEASURES)}")
    # A tranche-one share of 100 would leave nothing for tranche two.
    tranche_one = _percentage(block.get("tranche_one_percentage"), below_100=True)
    if tranche_one is None:
        errors.append(f"programmes.{code}.tranche_one_percentage must be a number above 0 and below 100")
    minimum_utilization = DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE
    if "minimum_utilization_percentage" in block:
        minimum_utilization = _percentage(block["minimum_utilization_percentage"])
        if minimum_utilization is None:
            errors.append(f"programmes.{code}.minimum_utilization_percentage must be a number above 0 "
                          "and at most 100")
    if errors:
        return None, errors
    return ProgrammeGrantSettings(
        grant_amount_source=source,
        tranche_one_percentage=tranche_one,
        utilization_measure=measure,
        minimum_utilization_percentage=minimum_utilization,
    ), []


def _percentage(value, below_100=False):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number <= 0 or number > 100 or (below_100 and number == 100):
        return None
    return number
