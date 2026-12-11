import json
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from calcrule_attendance_grant.apps import DEFAULT_CONFIG, CalcruleAttendanceGrantConfig
from calcrule_attendance_grant.config import payment_plan_parameters
from calcrule_attendance_grant.exceptions import AttendanceGrantConfigurationError
from calcrule_attendance_grant.parameters import GrantParameters
from calcrule_attendance_grant.programme_config import ProgrammeGrantSettings, parse_programmes

UPG = ProgrammeGrantSettings(grant_amount_source="payment_plan")
RMEP = ProgrammeGrantSettings(grant_amount_source="beneficiary_json")
UMEP = ProgrammeGrantSettings(grant_amount_source="beneficiary_json", utilization_measure="yes_no")


def payment_plan_stub(rule, benefit_plan_type="INDIVIDUAL", code="PP-AG", programme=None, programme_code="UPG"):
    return SimpleNamespace(
        code=code,
        json_ext={"calculation_rule": rule},
        benefit_plan=SimpleNamespace(
            code=programme_code,
            type=benefit_plan_type,
            json_ext={"allowed_grant_types": ["CASH", "EQUIPMENT"]} if programme is None else programme,
        ),
    )


class ProgrammeSettingsMixin:
    def setUp(self):
        super().setUp()
        patcher = patch.dict(CalcruleAttendanceGrantConfig.programmes, {"UPG": UPG, "RMEP": RMEP, "UMEP": UMEP},
                             clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)


class GrantParametersTest(ProgrammeSettingsMixin, SimpleTestCase):
    def rule(self, **overrides):
        return {"grant_component": "cash", "grant_amount": "1500", **overrides}

    def parse(self, programme_code="UPG", **overrides):
        return GrantParameters.from_payment_plan(payment_plan_stub(self.rule(**overrides),
                                                                   programme_code=programme_code))

    def assert_configuration_error(self, message, rule=None, **stub_overrides):
        plan = payment_plan_stub(self.rule() if rule is None else rule, **stub_overrides)
        with self.assertRaises(AttendanceGrantConfigurationError) as ctx:
            GrantParameters.from_payment_plan(plan)
        self.assertIn(message, ctx.exception.messages[0])
        return ctx.exception.messages[0]

    def test_defaults(self):
        params = self.parse()
        self.assertEqual(params.tranche, 1)
        self.assertEqual(params.grant_component, "cash")
        self.assertEqual(params.programme.allowed_grant_types, ("CASH", "EQUIPMENT"))
        self.assertEqual(params.grant_amount_source, "payment_plan")
        self.assertEqual(params.grant_amount, Decimal("1500"))
        self.assertEqual(params.tranche_percentage, Decimal("70"))
        self.assertIsNone(params.utilization_measure)
        self.assertFalse(params.programme.counts_completed_trainings_only)

    def test_the_programme_settings_come_from_the_module_configuration(self):
        settings = ProgrammeGrantSettings(grant_amount_source="payment_plan", tranche_one_percentage=Decimal("60"))
        with patch.dict(CalcruleAttendanceGrantConfig.programmes, {"UPG": settings}):
            self.assertEqual(self.parse().tranche_percentage, Decimal("60"))

    def modules(self, *modules):
        patcher = patch("calcrule_attendance_grant.parameters.programme_training_modules",
                        return_value=list(modules))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_old_plan_values_that_match_the_settings_are_accepted(self):
        self.modules(("Business", Decimal("80")), ("Marketing", Decimal("80")))
        # A blank tranche percentage meant 70; tranche one reads no utilization settings.
        params = self.parse(grant_amount_source="payment_plan", tranche_percentage="",
                            minimum_attendance_percentage="80", utilization_measure="yes_no")
        self.assertEqual((params.grant_amount_source, params.tranche_percentage), ("payment_plan", Decimal("70")))

    def test_old_plan_values_that_differ_from_the_settings_are_refused(self):
        self.modules(("Business", Decimal("80")), ("Marketing", Decimal("90")))
        message = self.assert_configuration_error(
            "the plan stores grant_amount_source beneficiary_json, but the rule now uses payment_plan "
            "from programme UPG's settings",
            rule=self.rule(grant_amount_source="beneficiary_json", tranche_percentage="60",
                           minimum_attendance_percentage="90"),
        )
        self.assertIn("the plan stores tranche_percentage 60, but the rule now uses 70", message)
        self.assertIn("the plan stores minimum_attendance_percentage 90, but the rule now uses 80 "
                      "from training module 'Business'", message)
        self.assertNotIn("'Marketing'", message)
        self.assertIn("manage.py attendance_grant_plan_settings --clear", message)

    def test_a_blank_tranche_percentage_meant_70_on_tranche_one(self):
        settings = ProgrammeGrantSettings(grant_amount_source="payment_plan", tranche_one_percentage=Decimal("60"))
        with patch.dict(CalcruleAttendanceGrantConfig.programmes, {"UPG": settings}):
            self.assert_configuration_error("the plan stores tranche_percentage 70, but the rule now uses 60",
                                            rule=self.rule(tranche_percentage=""))

    def test_old_tranche_two_values_are_compared_with_the_programme_settings(self):
        self.assert_configuration_error(
            "the plan stores utilization_measure yes_no, but the rule now uses percentage",
            rule=self.rule(tranche="2", utilization_measure="yes_no", minimum_utilization_percentage=""),
        )
        self.assert_configuration_error(
            "the plan stores minimum_utilization_percentage 90, but the rule now uses 80",
            rule=self.rule(tranche="2", minimum_utilization_percentage="90"),
        )
        # A blank percentage meant the rest of the grant, and tranche two checked no attendance.
        params = self.parse(tranche="2", tranche_percentage="", utilization_measure="percentage",
                            minimum_utilization_percentage="", minimum_attendance_percentage="95")
        self.assertEqual(params.tranche, 2)

    def test_a_programme_without_settings_is_a_configuration_error(self):
        self.assert_configuration_error(
            "programme JOBS has no settings under 'programmes' in the calcrule_attendance_grant module configuration",
            programme_code="JOBS")

    def test_reads_the_programme_disqualification_percentage(self):
        for value in (90, "90"):
            with self.subTest(value=value):
                plan = payment_plan_stub(self.rule(), programme={
                    "allowed_grant_types": ["CASH"], "training_disqualification_percentage": value})
                programme = GrantParameters.from_payment_plan(plan).programme
                self.assertEqual(programme.training_disqualification_percentage, Decimal("90"))
                self.assertTrue(programme.counts_completed_trainings_only)

    def test_the_forms_empty_choice_counts_as_missing(self):
        self.assert_configuration_error("grant_component must be one of cash, in_kind",
                                        rule=self.rule(grant_component="null"))

    def test_rejects_an_invalid_programme_disqualification_percentage(self):
        self.assert_configuration_error(
            "the programme's training_disqualification_percentage must be a number above 0 and at most 100",
            programme={"allowed_grant_types": ["CASH"], "training_disqualification_percentage": "ninety"},
        )

    def test_a_beneficiary_json_programme_needs_no_plan_amount(self):
        params = self.parse(programme_code="RMEP", grant_amount=None)
        self.assertEqual((params.grant_amount_source, params.grant_amount), ("beneficiary_json", None))
        self.assertIsNone(self.parse(programme_code="RMEP", grant_amount="2000").grant_amount)

    def test_rejects_a_missing_or_unknown_grant_component(self):
        for component in (None, "", "equipment"):
            with self.subTest(component=component):
                self.assert_configuration_error(
                    "grant_component must be one of cash, in_kind",
                    rule=self.rule(grant_component=component),
                )

    def test_rejects_an_in_kind_plan_for_a_cash_only_programme(self):
        self.assertEqual(self.parse(grant_component="in_kind").grant_component, "in_kind")
        self.assert_configuration_error(
            "an in_kind plan needs a programme that allows EQUIPMENT or SERVICE",
            rule=self.rule(grant_component="in_kind"),
            programme={"allowed_grant_types": ["CASH"]},
        )

    def test_rejects_missing_or_invalid_allowed_grant_types(self):
        for allowed in (None, [], "CASH", ["CASH", "CASH"], ["CASH", "LAND"]):
            with self.subTest(allowed=allowed):
                programme = {} if allowed is None else {"allowed_grant_types": allowed}
                self.assert_configuration_error(
                    "the programme's allowed_grant_types must list one or more of CASH, EQUIPMENT, SERVICE",
                    programme=programme,
                )

    def test_rejects_a_missing_or_invalid_plan_grant_amount(self):
        for amount in (None, "", "abc", "0", -5, True, "NaN"):
            with self.subTest(amount=amount):
                self.assert_configuration_error(
                    "grant_amount must be a positive number for this programme's tranche one",
                    rule=self.rule(grant_amount=amount),
                )

    def test_accepts_group_and_individual_programmes(self):
        for benefit_plan_type in ("GROUP", "INDIVIDUAL"):
            with self.subTest(benefit_plan_type=benefit_plan_type):
                plan = payment_plan_stub(self.rule(), benefit_plan_type=benefit_plan_type)
                self.assertEqual(GrantParameters.from_payment_plan(plan).grant_component, "cash")

    def test_a_tranche_two_plan_pays_the_rest_against_the_programmes_utilization_measure(self):
        params = self.parse(programme_code="RMEP", tranche=2, grant_amount="")
        self.assertEqual(
            (params.tranche, params.tranche_percentage, params.utilization_measure,
             params.minimum_utilization_percentage),
            (2, None, "percentage", Decimal("80")))
        self.assertEqual(self.parse(programme_code="UMEP", tranche="2").utilization_measure, "yes_no")
        # Tranche two pays against the grant recorded with tranche one, so UPG needs no amount.
        self.assertIsNone(self.parse(tranche=2, grant_amount="").grant_amount)
        self.assert_configuration_error("tranche two is paid in cash only",
                                        rule=self.rule(tranche=2, grant_component="in_kind"))
        self.assert_configuration_error("tranche must be 1 or 2", rule=self.rule(tranche=3))

    def test_lists_every_problem_with_the_plan_code(self):
        message = self.assert_configuration_error(
            "Payment plan PP-AG cannot be calculated", rule={"grant_component": "gold"})
        self.assertIn("grant_component must be one of cash, in_kind", message)
        self.assertIn("grant_amount must be a positive number", message)

    def test_rejects_a_plan_without_rule_parameters(self):
        plan = SimpleNamespace(code="PP-EMPTY", json_ext=None, benefit_plan=SimpleNamespace(
            code="UPG", type="INDIVIDUAL", json_ext={"allowed_grant_types": ["CASH"]}))
        with self.assertRaises(AttendanceGrantConfigurationError):
            GrantParameters.from_payment_plan(plan)


class ProgrammeConfigurationTest(SimpleTestCase):
    def test_the_default_configuration_covers_upg_rmep_and_umep(self):
        programmes, errors = parse_programmes(DEFAULT_CONFIG["programmes"])
        self.assertEqual(errors, [])
        self.assertEqual(programmes, {"UPG": UPG, "RMEP": RMEP, "UMEP": UMEP})
        self.assertEqual(programmes["UPG"].tranche_two_percentage, Decimal("30"))

    def test_settings_may_be_written_as_text(self):
        programmes, errors = parse_programmes({"UPG": {
            "grant_amount_source": "payment_plan", "tranche_one_percentage": "65.5",
            "utilization_measure": "percentage", "minimum_utilization_percentage": "75"}})
        self.assertEqual(errors, [])
        self.assertEqual((programmes["UPG"].tranche_one_percentage, programmes["UPG"].minimum_utilization_percentage),
                         (Decimal("65.5"), Decimal("75")))

    def test_every_invalid_setting_is_reported(self):
        cases = {
            "programmes must be a non-empty object": [],
            "programmes.UPG must be an object": {"UPG": "payment_plan"},
            "programmes.UPG.grant_amount_source must be one of": {"UPG": {
                "grant_amount_source": "fixed", "tranche_one_percentage": 70, "utilization_measure": "percentage"}},
            "programmes.UPG.utilization_measure must be one of": {"UPG": {
                "grant_amount_source": "payment_plan", "tranche_one_percentage": 70}},
            "programmes.UPG.tranche_one_percentage must be a number above 0 and below 100": {"UPG": {
                "grant_amount_source": "payment_plan", "tranche_one_percentage": 100, "utilization_measure": "yes_no"}},
            "programmes.UPG.minimum_utilization_percentage must be a number": {"UPG": {
                "grant_amount_source": "payment_plan", "tranche_one_percentage": 70, "utilization_measure": "yes_no",
                "minimum_utilization_percentage": 0}},
            "programmes.UPG.grant_amount is not a setting": {"UPG": {
                "grant_amount_source": "payment_plan", "tranche_one_percentage": 70, "utilization_measure": "yes_no",
                "grant_amount": 1000}},
        }
        for message, programmes in cases.items():
            with self.subTest(message=message):
                parsed, errors = parse_programmes(programmes)
                self.assertNotIn("UPG", parsed)
                self.assertTrue(any(message in error for error in errors), errors)

    def test_an_invalid_configuration_is_refused_when_saved(self):
        valid = SimpleNamespace(config=json.dumps(DEFAULT_CONFIG))
        CalcruleAttendanceGrantConfig.validate_configuration(valid)
        for config in ("not json", json.dumps([]), json.dumps({"programmes": {"UPG": {}}})):
            with self.subTest(config=config), self.assertRaises(ValidationError):
                CalcruleAttendanceGrantConfig.validate_configuration(SimpleNamespace(config=config))


class PaymentPlanFormTest(SimpleTestCase):
    def test_the_form_asks_only_for_what_differs_between_a_programmes_plans(self):
        parameters = payment_plan_parameters({"UPG": UPG, "RMEP": RMEP})
        self.assertEqual([(parameter["name"], parameter["type"]) for parameter in parameters], [
            ("tranche", "select"), ("grant_component", "select"),
            ("grant_amount", "number"), ("tranche_percentage", "computed"),
        ])

    def test_the_grant_amount_is_asked_only_for_tranche_one_of_programmes_paid_from_the_plan(self):
        parameters = {parameter["name"]: parameter for parameter in payment_plan_parameters({
            "UPG": UPG, "RMEP": RMEP, "UPG2": UPG})}
        self.assertEqual(parameters["grant_amount"]["relevance"],
                         'AND(PARAMS.tranche=1, OR(OBJECT.benefitPlan.code="UPG", OBJECT.benefitPlan.code="UPG2"))')
        parameters = {parameter["name"]: parameter for parameter in payment_plan_parameters({"RMEP": RMEP})}
        self.assertEqual(parameters["grant_amount"]["relevance"], "AND(PARAMS.tranche=1, FALSE)")

    def test_the_tranche_percentage_is_shown_from_the_programme_settings(self):
        settings = ProgrammeGrantSettings(grant_amount_source="beneficiary_json",
                                          tranche_one_percentage=Decimal("62.5"))
        tranche_percentage = payment_plan_parameters({"UPG": UPG, 'R"X': settings})[3]
        self.assertEqual(tranche_percentage["default"], (
            'IF(PARAMS.tranche=2, '
            'IF(OBJECT.benefitPlan.code="R""X", 37.5, IF(OBJECT.benefitPlan.code="UPG", 30, "")), '
            'IF(OBJECT.benefitPlan.code="R""X", 62.5, IF(OBJECT.benefitPlan.code="UPG", 70, "")))'
        ))
