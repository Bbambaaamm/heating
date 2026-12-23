"""Enforce the complete, non-auto-loaded #188 boundary, including writers."""
from copy import deepcopy
from pathlib import Path
import re
import unittest

import yaml

from scripts.thermostat_request_contract import ZONE_IDS

DIR = Path(__file__).resolve().parents[1] / "profiles" / "thermostat"
RELAY = "switch.kotel_rele_spinac"
CONTACT = "heating_thermostat_room_request_188"
CONTROL = {"input_boolean.topny_system_enable", "input_select.topny_rezim",
           "input_boolean.heating_service_mode"}
TEMPERATURE = "thermostat_188_room_targets"
EDIT = "thermostat_188_manual_room_edit"
SCHEDULE = "thermostat_188_end_manual_at_window"
BOOST = {f"thermostat_188_boost_{suffix}" for suffix in ("start", "auto_clear_button", "cancel")}
ALLOWED = {
    CONTACT: {("switch.turn_on", RELAY), ("switch.turn_off", RELAY)},
    TEMPERATURE: {("climate.set_hvac_mode", "{{ head }}"), ("climate.set_temperature", "{{ head }}")},
    EDIT: {("input_number.set_value", "{{ comfort_id }}"), ("timer.cancel", "{{ timer_id }}"),
           ("input_boolean.turn_on", "{{ manual }}"), ("input_select.select_option", "{{ kind }}")},
    SCHEDULE: {("input_boolean.turn_off", "{{ manual }}")},
    **{row: {("input_text.set_value", "input_text.boost_until_utc"),
             ("input_datetime.set_datetime", "input_datetime.boost_until"),
             ("input_select.select_option", "input_select.topny_rezim"),
             ("input_boolean.turn_off", "input_boolean.boost_now")} for row in BOOST},
}
ZONE_INPUTS = {f"{prefix}{zone}{suffix}" for zone in ZONE_IDS for prefix, suffix in (
    ("input_number.", "_last_comfort"), ("input_boolean.schedule_enable_", ""),
    ("input_boolean.", "_manual_override"), ("input_select.", "_manual_override_type"),
    ("timer.", "_manual_override"))}
HEADS = {f"climate.{z}" for z in ZONE_IDS}
SHARED = {"input_number.eco_temp_default", "input_number.boost_comfort_offset_c",
          "binary_sensor.thermostat_room_boost", "sensor.thermostat_room_windows"}
TIMING = {"input_boolean.boost_now", "input_datetime.boost_until",
          "input_text.boost_until_utc", "input_number.boost_minutes"}


def mappings(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from mappings(child)
    elif isinstance(value, list):
        for child in value:
            yield from mappings(child)


class ThermostatBoundary(unittest.TestCase):
    def setUp(self):
        self.parts = {p.stem: yaml.safe_load(p.read_text(encoding="utf-8")) for p in DIR.glob("*.yaml")}
        self.rows = {a["id"]: a for part in self.parts.values() for a in part["automation"]}

    def check_actions(self, row):
        seen = set()
        for step in mappings(row["action"]):
            self.assertFalse({"event", "device_id", "area_id", "scene", "service_template"} & step.keys())
            method = step.get("service", step.get("action"))
            if method is None:
                continue
            self.assertEqual(set(step["target"]), {"entity_id"})
            self.assertNotIn("entity_id", step.get("data", {}))
            pair = (method, step["target"]["entity_id"])
            self.assertIn(pair, ALLOWED[row["id"]])
            seen.add(pair)
        if row["id"] not in BOOST:
            self.assertEqual(seen, ALLOWED[row["id"]])

    def test_exact_owners_and_closed_set_of_actions(self):
        self.assertEqual(set(self.parts), {"room_request", "room_targets", "room_boost", "room_schedule"})
        self.assertEqual(set(self.rows), set(ALLOWED))
        self.assertEqual(sum(len(p["automation"]) for p in self.parts.values()), len(ALLOWED))
        for part in self.parts.values():
            self.assertLessEqual(set(part), {"automation", "template"})
        for row in self.rows.values():
            self.check_actions(row)
            for trigger in row["trigger"]:
                kind = trigger.get("platform", trigger.get("trigger"))
                self.assertIn(kind, {"state", "event", "homeassistant", "time", "time_pattern"})
                if kind == "event":
                    self.assertEqual(trigger["event_type"], "automation_reloaded")
                if kind == "homeassistant":
                    self.assertEqual(trigger["event"], "start")
        self.assertNotIn("profiles/thermostat", (DIR.parents[1] / "configuration.yaml").read_text())

    def test_room_sources_and_dynamic_bindings(self):
        row = self.rows[TEMPERATURE]
        self.assertEqual(set(row["action"][1]["variables"]["rooms"]), ZONE_IDS)
        self.assertEqual(set(self.rows[SCHEDULE]["action"][0]["repeat"]["for_each"]), ZONE_IDS)
        entity_ids = set()
        for trigger in row["trigger"]:
            entities = trigger.get("entity_id", [])
            entity_ids.update([entities] if isinstance(entities, str) else entities)
        self.assertEqual(entity_ids, HEADS | CONTROL | SHARED | ZONE_INPUTS)
        self.assertEqual(set(self.rows[EDIT]["trigger"][0]["entity_id"]), HEADS)
        self.assertEqual(self.rows[EDIT]["action"][0]["variables"]["head"], "{{ trigger.entity_id }}")
        self.assertEqual(self.rows[EDIT]["action"][0]["variables"]["zone"],
                         "{{ trigger.entity_id.split('.')[1] }}")
        binds = {k: v for obj in mappings(row["action"]) for k, v in obj.get("variables", {}).items()}
        self.assertEqual(binds["head"], "{{ 'climate.' ~ zone }}")
        self.assertEqual(binds["zone"], "{{ repeat.item }}")
        self.assertEqual(binds["manual"], "{{ 'input_boolean.' ~ zone ~ '_manual_override' }}")
        self.assertEqual(binds["comfort_id"], "{{ 'input_number.' ~ zone ~ '_last_comfort' }}")
        self.assertEqual(binds["kind"], "{{ 'input_select.' ~ zone ~ '_manual_override_type' }}")
        self.assertEqual(binds["timer_id"], "{{ 'timer.' ~ zone ~ '_manual_override' }}")
        self.assertNotIn("state_attr(head,'temperature')", binds["desired"].replace(" ", ""))
        self.assertNotIn("state_attr(head,'temperature')", binds["target"].replace(" ", ""))

    def test_no_boiler_data_or_other_controllers_in_room_packages(self):
        methods = {method for pairs in ALLOWED.values() for method, _ in pairs}
        allowed = HEADS | ZONE_INPUTS | SHARED | CONTROL | TIMING | methods
        for name in ("room_boost", "room_targets", "room_schedule"):
            source = str(self.parts[name])
            ids = set(re.findall(
                r"(?<![a-z_])(?:input_boolean|input_number|input_select|input_text|input_datetime|sensor|"
                r"binary_sensor|timer|switch|climate|automation|script|select|number)\.[a-z0-9_]+", source))
            self.assertFalse(ids - allowed - {"input_boolean.schedule_enable_"}, ids - allowed)
            self.assertNotRegex(source.lower(), r"boiler_|kotel_|flow_state|hydraul|lockout|ems[-_]|"
                                                r"system_bus|heating_reconcile|states\.switch|states\.sensor|"
                                                r"states\.binary_sensor|script\.|mqtt\.|homeassistant\.turn")
        schedule = str(self.parts["room_schedule"]["template"])
        self.assertIn("integration_entities('scheduler')", schedule)

    def test_reject_injected_writers(self):
        for service, entity in (("switch.turn_off", RELAY), ("input_boolean.turn_off", "input_boolean.topny_system_enable"),
                                ("script.turn_on", "script.heating_apply_zone_target")):
            injected = deepcopy(self.rows[TEMPERATURE])
            injected["action"].append({"service": service, "target": {"entity_id": entity}})
            with self.assertRaises(AssertionError):
                self.check_actions(injected)
