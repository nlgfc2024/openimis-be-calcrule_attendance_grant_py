"""List, and optionally clear, the settings older forms stored on attendance-grant plans.

Run it after deploying the programme settings and before the next payroll: each plan
that still stores an old setting is listed with any value that differs from the
setting the rule now uses. Such a plan cannot be calculated until the programme or
training module settings match, or its old values are cleared with --clear.
"""
from django.core.management.base import BaseCommand, CommandError

from calcrule_attendance_grant.legacy_settings import (
    legacy_conflicts,
    programme_training_modules,
    stored_legacy_settings,
)


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--plan", action="append", default=[], metavar="CODE",
                            help="Only this payment plan (repeat for several).")
        parser.add_argument("--clear", action="store_true",
                            help="Remove the old settings from the listed plans. Check the programme and "
                                 "training module settings first: the plans are then paid with those.")
        parser.add_argument("--username", help="User recorded in the plans' history; required with --clear.")

    def handle(self, *args, **options):
        from contribution_plan.models import PaymentPlan

        from calcrule_attendance_grant.calculation_rule import AttendanceGrantCalculationRule
        from calcrule_attendance_grant.parameters import GrantParameters, programme_grant_settings
        from calcrule_attendance_grant.programme import ProgrammeSettings

        if options["clear"] and not options["username"]:
            raise CommandError("--clear needs --username, the user recorded in the plans' history.")
        plans = PaymentPlan.objects.filter(
            calculation=AttendanceGrantCalculationRule.uuid, is_deleted=False,
        ).order_by("code")
        if options["plan"]:
            plans = plans.filter(code__in=options["plan"])

        found = 0
        for plan in plans:
            json_ext = plan.json_ext if isinstance(plan.json_ext, dict) else {}
            rule = json_ext.get("calculation_rule")
            rule = rule if isinstance(rule, dict) else {}
            stored = stored_legacy_settings(rule)
            if not stored:
                continue
            found += 1
            programme_code = getattr(plan.benefit_plan, "code", None)
            self.stdout.write(f"{plan.code} (programme {programme_code}): stores "
                              + ", ".join(f"{key}={value!r}" for key, value in stored.items()))
            settings = programme_grant_settings(plan.benefit_plan)
            if settings is None:
                self.stdout.write(f"  programme {programme_code} has no settings in the module configuration")
            else:
                programme = ProgrammeSettings.from_benefit_plan(plan.benefit_plan, [])
                conflicts = legacy_conflicts(
                    rule, GrantParameters.tranche_of(rule), programme_code, settings,
                    lambda: programme_training_modules(plan.benefit_plan,
                                                       programme.training_disqualification_percentage),
                )
                for conflict in conflicts:
                    self.stdout.write(f"  differs: {conflict}")
                if not conflicts:
                    self.stdout.write("  matches the settings the rule now uses")
            if options["clear"]:
                plan.json_ext = {**json_ext, "calculation_rule": {
                    key: value for key, value in rule.items() if key not in stored}}
                plan.save(username=options["username"])
                self.stdout.write("  cleared")
        self.stdout.write(f"{found} payment plan(s) store old settings.")
