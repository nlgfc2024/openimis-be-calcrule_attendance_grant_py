import importlib
import inspect
import json
import logging

from django.apps import AppConfig
from django.core.exceptions import ValidationError

from calcrule_attendance_grant.programme_config import DEFAULT_PROGRAMMES, parse_programmes

logger = logging.getLogger(__name__)

MODULE_NAME = "calcrule_attendance_grant"

DEFAULT_CONFIG = {
    # Settings per programme code: grant_amount_source, tranche_one_percentage,
    # utilization_measure and minimum_utilization_percentage. See README.
    "programmes": DEFAULT_PROGRAMMES,
}


def read_all_calculation_rules():
    """Register this module's calculation rules with the calculation module."""
    from calculation.apps import CALCULATION_RULES

    module = importlib.import_module("calcrule_attendance_grant.calculation_rule")
    for _name, cls in inspect.getmembers(module, inspect.isclass):
        if cls.__module__ == module.__name__ and cls not in CALCULATION_RULES:
            CALCULATION_RULES.append(cls)
            cls.ready()


class CalcruleAttendanceGrantConfig(AppConfig):
    name = MODULE_NAME
    verbose_name = "Calculation rule: attendance grant"

    # {programme code: ProgrammeGrantSettings}
    programmes = parse_programmes(DEFAULT_PROGRAMMES)[0]

    def ready(self):
        from core.models import ModuleConfiguration
        from core.module_config_registry import register_reloader, register_validator

        config = ModuleConfiguration.get_or_default(MODULE_NAME, DEFAULT_CONFIG)
        errors = self.configuration_errors(config)
        if errors:
            logger.error("Invalid attendance-grant configuration, using the defaults: %s", "; ".join(errors))
            config = DEFAULT_CONFIG
        self._load_config(config)
        register_reloader(MODULE_NAME, self._reload_module_config)
        register_validator(MODULE_NAME, self.validate_configuration)
        read_all_calculation_rules()

    @staticmethod
    def configuration_errors(config):
        if not isinstance(config, dict):
            return ["the configuration must be a JSON object"]
        return parse_programmes(config.get("programmes", DEFAULT_CONFIG["programmes"]))[1]

    @classmethod
    def validate_configuration(cls, instance):
        try:
            config = json.loads(instance.config)
        except (ValueError, TypeError) as error:
            raise ValidationError({"config": "Configuration must be valid JSON."}) from error
        errors = cls.configuration_errors(config)
        if errors:
            raise ValidationError({"config": "; ".join(errors)})

    @classmethod
    def _reload_module_config(cls, instance):
        try:
            cls.validate_configuration(instance)
        except ValidationError:
            logger.exception("Rejected invalid attendance-grant configuration; keeping previous settings")
            return
        cls._load_config(json.loads(instance.config))

    @classmethod
    def _load_config(cls, config):
        cls.programmes = parse_programmes(config.get("programmes", DEFAULT_CONFIG["programmes"]))[0]
        # The Payment Plan form's inputs depend on the programme settings.
        from calcrule_attendance_grant.calculation_rule import AttendanceGrantCalculationRule
        AttendanceGrantCalculationRule.refresh_parameters(cls.programmes)
