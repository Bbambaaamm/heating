"""Diagnostic-only regression checks against canonical YAML."""
import pathlib
import unittest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]

class DiagnosticWatchdogTests(unittest.TestCase):
    def test_required_ids_match_active_v4(self):
        data = yaml.safe_load((ROOT / "heating/control/reliability_failsafe.yaml").read_text())
        sensor = next(s for group in data["template"] for s in group.get("binary_sensor", []) if s["unique_id"] == "heating_core_automations_healthy")
        import re
        lists = [set(re.findall(r"'([^']+)'", re.search(r"required_ids = \[(.*?)\]", t, re.S).group(1))) for t in (sensor["state"], sensor["attributes"]["missing_ids"])]
        self.assertEqual(*lists)
        for old in ("heating_boiler_low_flow_package_guard", "kotel_turn_on_by_policy"):
            self.assertNotIn(old, lists[0])
        root = yaml.safe_load((ROOT / "automations.yaml").read_text())
        by_id = {str(a.get("id")): a for a in root}
        for aid in ("1790189620167", "1791543743116", "1790189549824", "heating_v4_relay_lockout_guard", "1791376426962"):
            self.assertIn(aid, lists[0])
            self.assertIs(by_id[aid]["initial_state"], True)
        for aid in ("heating_service_mode_package_hard_guard", "kotel_turn_off_by_policy", "heating_startup_schedule_sync"):
            self.assertIn(aid, lists[0])

    def test_manual_guard_before_and_after_wait(self):
        root = yaml.safe_load((ROOT / "automations.yaml").read_text())
        item = next(a for a in root if str(a.get("id")) == "1790498888958")
        seq = item["action"][0]["choose"][2]["sequence"]
        wait = next(i for i, x in enumerate(seq) if "delay" in x)
        notify = next(i for i, x in enumerate(seq) if x.get("action") == "persistent_notification.create")
        for part in (seq[:wait], seq[wait+1:notify]):
            conditions = {x.get("entity_id"): x.get("state") for x in part if x.get("condition") == "state"}
            self.assertEqual(conditions["input_select.heating_flow_state_v4"], "NORMAL")
            self.assertEqual(conditions["input_boolean.heating_service_mode"], "off")
            self.assertEqual(conditions["input_boolean.heating_fault_recovery_pending"], "off")
            self.assertEqual(conditions["input_boolean.heating_restore_verified"], "on")
        templates = [x.get("value_template", "") for x in seq[wait+1:notify]]
        self.assertTrue(any("state_attr(climate_entity, 'temperature')" in t for t in templates))
        self.assertTrue(any("trigger.to_state.context.user_id is not none or" in t and ">= 120" in t for t in templates))
        self.assertEqual({x["action"] for x in seq if "action" in x}, {"persistent_notification.create", "logbook.log"})
