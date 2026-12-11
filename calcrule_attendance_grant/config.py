# The Payment Plan form's inputs for the rule. parameters.py reads, defaults and
# validates the values the form stores under PaymentPlan.json_ext["calculation_rule"].
from calcrule_attendance_grant.programme_config import (
    DEFAULT_PROGRAMMES,
    GRANT_SOURCE_PAYMENT_PLAN,
    parse_programmes,
)

PAYMENT_PLAN_RIGHTS = {"read": "157101", "write": "157102", "update": "157103", "replace": "157206"}
# "null" is the empty choice: a plan saved without choosing fails with a clear error.
NO_CHOICE = {"value": "null", "label": {"en": "", "fr": ""}}

# The plan keeps only what differs between a programme's payment plans. The
# programme settings (grant source, tranche percentage, utilization) come from the
# module configuration, and the attendance minimum from each training module.
#
# The form's formulas use the calculation frontend's variables: PARAMS.<name> is
# another input of this plan and OBJECT.benefitPlan.code the plan's programme code.
TRANCHE = "PARAMS.tranche"
PROGRAMME_CODE = "OBJECT.benefitPlan.code"


def _text(value):
    return '"%s"' % str(value).replace('"', '""')


def _number(value):
    return f"{value.normalize():f}" if hasattr(value, "normalize") else str(value)


def _is_programme(codes):
    """A formula that is TRUE for a plan of one of ``codes``."""
    if not codes:
        return "FALSE"
    return "OR(%s)" % ", ".join(f"{PROGRAMME_CODE}={_text(code)}" for code in sorted(codes))


def _by_programme(values):
    """A formula giving the plan's programme's value from {code: value}, blank for others."""
    formula = '""'
    for code, value in sorted(values.items(), reverse=True):
        formula = f"IF({PROGRAMME_CODE}={_text(code)}, {_number(value)}, {formula})"
    return formula


def payment_plan_parameters(programmes):
    """The Payment Plan form's inputs for programmes {code: ProgrammeGrantSettings}."""
    plan_grant_codes = [code for code, settings in programmes.items()
                        if settings.grant_amount_source == GRANT_SOURCE_PAYMENT_PLAN]
    tranche_one = _by_programme({code: settings.tranche_one_percentage for code, settings in programmes.items()})
    tranche_two = _by_programme({code: settings.tranche_two_percentage for code, settings in programmes.items()})
    return [
        {
            "type": "select",
            "name": "tranche",
            "label": {"en": "Tranche", "fr": "Tranche"},
            "rights": PAYMENT_PLAN_RIGHTS,
            "relevance": "True",
            "optionSet": [
                {"value": "1", "label": {"en": "Tranche 1", "fr": "Tranche 1"}},
                {"value": "2", "label": {"en": "Tranche 2 (cash)", "fr": "Tranche 2 (espèces)"}},
            ],
            "default": "1",
        },
        {
            "type": "select",
            "name": "grant_component",
            "label": {"en": "Grant part paid", "fr": "Partie de la subvention payée"},
            "rights": PAYMENT_PLAN_RIGHTS,
            "relevance": "True",
            "optionSet": [
                NO_CHOICE,
                {"value": "cash", "label": {"en": "Cash", "fr": "Espèces"}},
                {"value": "in_kind", "label": {"en": "Equipment and service", "fr": "Équipement et service"}},
            ],
            "default": "null",
        },
        {
            # Only tranche one of a programme whose grant is set on the payment plan.
            "type": "number",
            "name": "grant_amount",
            "label": {"en": "Grant amount", "fr": "Montant de la subvention"},
            "rights": PAYMENT_PLAN_RIGHTS,
            "relevance": f"AND({TRANCHE}=1, {_is_programme(plan_grant_codes)})",
            "condition": "INPUT>0",
            "default": "",
        },
        {
            # Read-only and not stored: the programme's share for the plan's tranche.
            "type": "computed",
            "name": "tranche_percentage",
            "label": {"en": "Tranche percentage of a grant with cash", "fr": "Pourcentage de la tranche"},
            "rights": PAYMENT_PLAN_RIGHTS,
            "relevance": "True",
            "default": f"IF({TRANCHE}=2, {tranche_two}, {tranche_one})",
        },
    ]


def class_rule_param_validation(programmes):
    return [{"class": "PaymentPlan", "parameters": payment_plan_parameters(programmes)}]


CLASS_RULE_PARAM_VALIDATION = class_rule_param_validation(parse_programmes(DEFAULT_PROGRAMMES)[0])

FROM_TO = None

DESCRIPTION_ATTENDANCE_GRANT_CALCULATION = (
    "Calculation rule for training grants paid in tranches. A beneficiary is paid "
    "the cash or in-kind part of a tranche of their grant when every module of their "
    "training reaches the module's attendance minimum and their plan is approved."
)
