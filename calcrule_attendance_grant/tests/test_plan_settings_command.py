from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from calcrule_attendance_grant.tests.test_calculation_rule import AttendanceGrantRunMixin

COMMAND = "attendance_grant_plan_settings"


class PlanSettingsCommandTest(AttendanceGrantRunMixin, TestCase):
    """Lists and clears the settings older forms stored on attendance-grant plans."""
    default_rule = {"grant_component": "cash"}

    @classmethod
    def setUpTestData(cls):
        cls.set_up_programme('AGCMD', ["CASH", "EQUIPMENT"])

    def run_command(self, *args):
        out = StringIO()
        call_command(COMMAND, *args, stdout=out)
        return out.getvalue()

    def test_lists_plans_with_old_settings_and_what_differs(self):
        matching = self.payment_plan(grant_amount_source="beneficiary_json", tranche_percentage="",
                                     minimum_attendance_percentage=80)
        differing = self.payment_plan(tranche="2", utilization_measure="yes_no")
        current = self.payment_plan()
        output = self.run_command()
        self.assertIn(f"{matching.code} (programme AGCMD): stores grant_amount_source='beneficiary_json', "
                      "tranche_percentage='', minimum_attendance_percentage=80\n"
                      "  matches the settings the rule now uses", output)
        self.assertIn(f"{differing.code} (programme AGCMD): stores utilization_measure='yes_no'\n"
                      "  differs: the plan stores utilization_measure yes_no, but the rule now uses "
                      "percentage from programme AGCMD's settings", output)
        self.assertNotIn(current.code, output)
        self.assertIn("2 payment plan(s) store old settings.", output)

    def test_clear_removes_the_old_settings_from_the_chosen_plans(self):
        chosen = self.payment_plan(tranche="2", utilization_measure="yes_no", grant_amount_source="null")
        other = self.payment_plan(tranche="2", utilization_measure="yes_no")
        output = self.run_command("--clear", "--plan", chosen.code, "--username", self.user.username)
        self.assertIn("  cleared", output)
        chosen.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(chosen.json_ext["calculation_rule"], {"grant_component": "cash", "tranche": "2"})
        self.assertEqual(other.json_ext["calculation_rule"]["utilization_measure"], "yes_no")
        self.assertIn("0 payment plan(s)", self.run_command("--plan", chosen.code))

    def test_clear_needs_a_username_for_the_history(self):
        with self.assertRaisesMessage(CommandError, "--clear needs --username"):
            self.run_command("--clear")
