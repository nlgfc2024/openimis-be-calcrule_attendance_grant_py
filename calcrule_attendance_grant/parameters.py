"""PaymentPlan parameters of the attendance-grant rule.

The Payment Plan UI stores the rule's parameters under
``PaymentPlan.json_ext["calculation_rule"]``, usually as text: the tranche, the grant
part paid and, for a programme whose grant is set on the plan, the grant amount. This
module reads and validates them together with the programme's settings from the
module configuration (programme_config).
"""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from calcrule_attendance_grant.exceptions import AttendanceGrantConfigurationError
from calcrule_attendance_grant.grants import GRANT_COMPONENT_IN_KIND, GRANT_COMPONENTS, IN_KIND_TYPES
from calcrule_attendance_grant.legacy_settings import CLEAR_HINT, legacy_conflicts, programme_training_modules
from calcrule_attendance_grant.programme import ProgrammeSettings
from calcrule_attendance_grant.programme_config import (  # noqa: F401 - re-exported for callers
    DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE,
    DEFAULT_TRANCHE_ONE_PERCENTAGE,
    GRANT_SOURCE_BENEFICIARY_JSON,
    GRANT_SOURCE_PAYMENT_PLAN,
    GRANT_SOURCES,
    UTILIZATION_MEASURES,
    UTILIZATION_PERCENTAGE,
    UTILIZATION_YES_NO,
)

TRANCHES = (1, 2)


def _is_blank(value):
    # "null" is the Payment Plan form's empty choice.
    return value is None or (isinstance(value, str) and value.strip() in ("", "null"))


def _parse_decimal(value):
    """A finite Decimal from a number or numeric text, else None."""
    if isinstance(value, bool) or _is_blank(value):
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def programme_grant_settings(benefit_plan):
    """The module configuration's settings for the programme, or None."""
    from calcrule_attendance_grant.apps import CalcruleAttendanceGrantConfig

    return CalcruleAttendanceGrantConfig.programmes.get(getattr(benefit_plan, "code", None))


@dataclass(frozen=True)
class GrantParameters:
    # "cash" or "in_kind": the part of each tranche this plan pays.
    grant_component: str
    grant_amount_source: str
    grant_amount: Decimal
    # The programme's tranche-one share; None on a tranche-two plan, which pays the
    # rest of each grant.
    tranche_percentage: Decimal
    # Settings of the programme (BenefitPlan) the plan pays.
    programme: ProgrammeSettings = ProgrammeSettings()
    # 1 or 2. Tranche two is paid in cash, once the first tranche is reconciled and
    # the beneficiary's utilization assessment meets the programme's settings.
    tranche: int = 1
    utilization_measure: str = None
    minimum_utilization_percentage: Decimal = DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE

    @classmethod
    def from_payment_plan(cls, payment_plan):
        """Read and validate the plan's parameters and its programme's settings.

        Raises AttendanceGrantConfigurationError listing every problem found.
        """
        errors = []
        json_ext = payment_plan.json_ext if isinstance(payment_plan.json_ext, dict) else {}
        rule = json_ext.get("calculation_rule")
        rule = rule if isinstance(rule, dict) else {}

        tranche = cls.tranche_of(rule, errors)

        component = None if _is_blank(rule.get("grant_component")) else rule.get("grant_component")
        if component not in GRANT_COMPONENTS:
            errors.append("grant_component must be one of %s" % ", ".join(GRANT_COMPONENTS))
        elif tranche == 2 and component == GRANT_COMPONENT_IN_KIND:
            errors.append("tranche two is paid in cash only, so its plans need grant_component cash")

        settings = programme_grant_settings(payment_plan.benefit_plan)
        if settings is None:
            errors.append(
                "programme %s has no settings under 'programmes' in the calcrule_attendance_grant "
                "module configuration" % getattr(payment_plan.benefit_plan, "code", None)
            )

        grant_amount = None
        if settings and tranche == 1 and settings.grant_amount_source == GRANT_SOURCE_PAYMENT_PLAN:
            grant_amount = _parse_decimal(rule.get("grant_amount"))
            if grant_amount is None or grant_amount <= 0:
                errors.append("grant_amount must be a positive number for this programme's tranche one")

        # The modules come from each beneficiary's training, a tick always means
        # attended, and the programme decides which training status counts.
        programme = ProgrammeSettings.from_benefit_plan(payment_plan.benefit_plan, errors)
        if component == GRANT_COMPONENT_IN_KIND and programme.allowed_grant_types and not any(
                grant_type in programme.allowed_grant_types for grant_type in IN_KIND_TYPES):
            errors.append("an in_kind plan needs a programme that allows EQUIPMENT or SERVICE")

        # A plan saved by an older form may still store settings that now come from
        # the programme and its training modules; it must not be paid on other terms.
        if settings:
            conflicts = legacy_conflicts(
                rule, tranche, getattr(payment_plan.benefit_plan, "code", None), settings,
                lambda: programme_training_modules(payment_plan.benefit_plan,
                                                   programme.training_disqualification_percentage),
            )
            if conflicts:
                errors.extend([*conflicts, CLEAR_HINT])

        if errors:
            raise AttendanceGrantConfigurationError(
                "Payment plan %s cannot be calculated with the attendance-grant rule: %s."
                % (payment_plan.code, "; ".join(errors))
            )
        return cls(
            grant_component=component,
            grant_amount_source=settings.grant_amount_source,
            grant_amount=grant_amount,
            # Tranche two pays the rest of each grant after its recorded tranche one.
            tranche_percentage=settings.tranche_one_percentage if tranche == 1 else None,
            programme=programme,
            tranche=tranche,
            utilization_measure=settings.utilization_measure if tranche == 2 else None,
            minimum_utilization_percentage=settings.minimum_utilization_percentage,
        )

    @classmethod
    def tranche_of(cls, rule, errors=None):
        """The tranche a plan pays, 1 when unset (the form stores choices as text or numbers)."""
        value = rule.get("tranche")
        if _is_blank(value):
            return 1
        number = _parse_decimal(value)
        if number is None or number not in TRANCHES:
            if errors is not None:
                errors.append("tranche must be 1 or 2")
            return 1
        return int(number)
