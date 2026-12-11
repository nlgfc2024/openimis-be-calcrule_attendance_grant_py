"""Settings that older Payment Plan forms stored on each plan.

The grant source, tranche percentage, attendance minimum and utilization settings
used to be entered on every payment plan. The rule now takes them from the
programme settings in the module configuration (programme_config) and from each
training module. A plan that still stores one of them with a different value would
otherwise be paid on different terms without notice, so it is refused until the
settings match or its old values are cleared with
``manage.py attendance_grant_plan_settings --clear``.

The old rule's meaning is kept: a blank tranche percentage meant 70 for tranche one
and "the rest" for tranche two, a blank minimum utilization meant 80, and each
tranche read only its own settings.
"""
from decimal import Decimal, InvalidOperation

from calcrule_attendance_grant.programme_config import (
    DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE,
    DEFAULT_TRANCHE_ONE_PERCENTAGE,
    UTILIZATION_PERCENTAGE,
)

LEGACY_KEYS = (
    "grant_amount_source",
    "tranche_percentage",
    "minimum_attendance_percentage",
    "utilization_measure",
    "minimum_utilization_percentage",
)

CLEAR_HINT = (
    "set the programme or training module settings to match, or, once they are right, "
    "clear the plan's old values with manage.py attendance_grant_plan_settings --clear"
)


def stored_legacy_settings(rule):
    """The old settings the plan's rule parameters still hold, blank ones included."""
    return {key: rule[key] for key in LEGACY_KEYS if key in rule}


def legacy_conflicts(rule, tranche, programme_code, settings, training_modules):
    """Messages for each old plan value that differs from the value the rule now uses.

    ``settings`` are the programme's ProgrammeGrantSettings; ``training_modules`` a
    callable returning [(module name, minimum attendance it now applies)] for the
    programme, only called when the plan stores an attendance minimum.
    """
    stored = stored_legacy_settings(rule)
    if not stored:
        return []
    source = "programme %s's settings" % programme_code
    conflicts = []

    def differs(key, old, new, where):
        if old != new:
            conflicts.append("the plan stores %s %s, but the rule now uses %s from %s"
                             % (key, _show(old), _show(new), where))

    if tranche == 1:
        if not _blank(stored.get("grant_amount_source")):
            differs("grant_amount_source", stored["grant_amount_source"], settings.grant_amount_source, source)
        if "tranche_percentage" in stored:
            old = _decimal(stored["tranche_percentage"], DEFAULT_TRANCHE_ONE_PERCENTAGE)
            differs("tranche_percentage", old, settings.tranche_one_percentage, source)
        if not _blank(stored.get("minimum_attendance_percentage")):
            old = _decimal(stored["minimum_attendance_percentage"])
            for name, minimum in training_modules():
                differs("minimum_attendance_percentage", old, minimum, "training module '%s'" % name)
    else:
        if not _blank(stored.get("tranche_percentage")):
            old = _decimal(stored["tranche_percentage"])
            differs("tranche_percentage", old, settings.tranche_two_percentage, source)
        if not _blank(stored.get("utilization_measure")):
            differs("utilization_measure", stored["utilization_measure"], settings.utilization_measure, source)
        if "minimum_utilization_percentage" in stored and settings.utilization_measure == UTILIZATION_PERCENTAGE:
            old = _decimal(stored["minimum_utilization_percentage"], DEFAULT_MINIMUM_UTILIZATION_PERCENTAGE)
            differs("minimum_utilization_percentage", old, settings.minimum_utilization_percentage, source)
    return conflicts


def programme_training_modules(benefit_plan, disqualification_percentage):
    """[(name, minimum attendance)] of the programme's live training modules."""
    from project_social_protection.models import Activity

    from calcrule_attendance_grant.attendance import _module_minimum

    modules = Activity.objects.filter(benefit_plans=benefit_plan, is_deleted=False).order_by("name")
    return [
        (module.name, _module_minimum(
            {"minimum_attendance_percentage": getattr(module, "minimum_attendance_percentage", None)},
            disqualification_percentage,
        ))
        for module in modules
    ]


def _blank(value):
    # "null" is the Payment Plan form's empty choice.
    return value is None or (isinstance(value, str) and value.strip() in ("", "null"))


def _decimal(value, default=None):
    if _blank(value):
        return default
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        # Not a number: shown as stored, so it never matches a setting.
        return str(value)


def _show(value):
    return f"{value.normalize():f}" if isinstance(value, Decimal) else str(value)
