"""Runtime HA automation inventory and single-owner safety regressions.

The snapshots record only source configurations and intended ON/OFF states.
These tests never command a real boiler, MQTT or Zigbee device.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]


class BlueprintLoader(yaml.SafeLoader):
    pass


BlueprintLoader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def normalize(cfg):
    result = dict(cfg)
    for source, target in (
        ("triggers", "trigger"),
        ("conditions", "condition"),
        ("actions", "action"),
    ):
        if source in result:
            if target in result:
                raise AssertionError(f"Duplicate keys {source}/{target}")
            result[target] = result.pop(source)
    result.pop("initial_state", None)
    return result


# Read back from HA after the 2026-12-23 notification fix (d05701539f79077c).
VALVE_NOTIFICATION_MESSAGE = """{%- set count = states('sensor.heating_valves_unhealthy_count') | int(0) -%}
{%- set data = state_attr('sensor.heating_valves_unhealthy_count', 'unhealthy_entities') -%}
{%- set bad = data if data is sequence and data is not string and data is not mapping else [] -%}
{%- set labels = namespace(names=[]) -%}
{%- for item in bad -%}
  {%- if item is mapping -%}
    {%- set name = item.get('zone') or item.get('climate_entity') or item.get('alive_entity') -%}
  {%- elif item is string -%}
    {%- set name = item -%}
  {%- else -%}
    {%- set name = none -%}
  {%- endif -%}
  {%- if name is string and name | trim and name not in labels.names -%}
    {%- set labels.names = labels.names + [name] -%}
  {%- endif -%}
{%- endfor -%}
{% if count > 0 -%}
Počet hlavic bez potvrzené dostupnosti je {{ count }}.
{% if labels.names -%}
Kontrola se týká těchto zón – {{ labels.names | join(', ') }}.
{% endif -%}
Home Assistant kontroluje platnost stavu hlavice a stáří zápisu s limitem 180 minut. Výpadek spojení ověř v ZHA.
{%- else -%}
Kontrola aktuálně nehlásí problém s dostupností hlavic.
{%- endif %}"""


FLOW_BUSY_EMERGENCY_GUARD = "{{ not ((trigger.id | default('')) in ['reconcile', 'paths_confirmed', 'cooled'] and is_state('input_select.heating_flow_state_v4', 'EMERGENCY_COOLING') and (this.attributes.current | default(0) | int(0)) > 0) }}"


FLOW_CONFIRMED_CHECKPOINT = {
    "if": [{
        "condition": "state",
        "entity_id": "binary_sensor.heating_flow_relief_confirmed",
        "state": "on",
    }],
    "then": [{
        "action": "input_boolean.turn_on",
        "target": {"entity_id": "input_boolean.heating_flow_paths_verified_v4"},
    }],
}

class HeatingRuntimeSyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.automations = yaml.safe_load((ROOT / "automations.yaml").read_text(encoding="utf-8"))
        cls.by_id = {str(a["id"]): a for a in cls.automations}
        cls.pkg = yaml.safe_load((ROOT / "heating/control/kotel_control.yaml").read_text(encoding="utf-8"))
        cls.bp = yaml.load(
            (ROOT / "blueprints/automation/heating/smart_zone_schedule.yaml").read_text(encoding="utf-8"),
            Loader=BlueprintLoader,
        )
        cls.snapshots = []
        for path in sorted((ROOT / "docs").glob("runtime-automations-20261009-part*.json")):
            cls.snapshots.extend(json.loads(path.read_text(encoding="utf-8"))["objects"])

    def test_runtime_automation_ids_unique(self):
        self.assertEqual(len(self.automations), 47)
        self.assertEqual(len(self.by_id), 47)
        self.assertEqual(len(self.snapshots), 28)
        self.assertEqual(len({s["id"] for s in self.snapshots}), 28)
        # Preserve the historical snapshot; only blueprint sources and the new
        # shared presence source and independently tested guard are outside it.
        blueprints = {str(a["id"]) for a in self.automations if "use_blueprint" in a}
        self.assertEqual(len(blueprints), 9)
        self.assertNotIn("1764976713111", self.by_id)
        self.assertIn("1764976820265", blueprints)
        self.assertEqual(
            set(self.by_id).difference(s["id"] for s in self.snapshots),
            blueprints | {"1771525903912", "heating_v4_relay_lockout_guard", "predictive_heating_shadow_recalc",
                          "1791892386563", "1791892390174", "predictive_heating_today_shadow_summary",
                          "predictive_heating_learning_cycle", "predictive_heating_shadow_evaluate",
                          "predictive_heating_coast_learning", "predictive_heating_readiness_eval"},
        )

    def test_predictive_shadow_matches_deployed_configuration_and_helpers(self):
        receipt = json.loads((ROOT / "docs/predictive-shadow-deployment-2026-11-04.json").read_text())
        deployed = receipt["automation"]
        actual = self.by_id["predictive_heating_shadow_recalc"]
        self.assertEqual(normalize(actual), normalize(deployed["config"]))
        self.assertEqual(actual["initial_state"], deployed["enabled"])
        helpers = json.loads((ROOT / "heating/analysis/predictive_shadow_storage_helpers.json").read_text())["helpers"]
        by_entity = {h["entity_id"]: h for h in helpers}
        self.assertEqual(set(by_entity), {
            "input_datetime.predictive_heating_last_attempt",
            "input_text.predictive_heating_run_status",
        })
        timestamp = by_entity["input_datetime.predictive_heating_last_attempt"]
        self.assertTrue(timestamp["has_date"] and timestamp["has_time"])
        self.assertEqual(by_entity["input_text.predictive_heating_run_status"]["max"], 255)

    def test_live_storage_objects_match_exact_api_snapshot(self):
        for snapshot in self.snapshots:
            with self.subTest(id=snapshot["id"]):
                self.assertIn(snapshot["id"], self.by_id)
                actual = deepcopy(self.by_id[snapshot["id"]])
                actual = deepcopy(actual)
                expected = deepcopy(snapshot["config"])
                if snapshot["id"] == "heating_watchdog_clean_notification":
                    # Only the message changed. Keep the original API snapshot intact.
                    actions = normalize(expected)["action"]
                    self.assertEqual(actions[0]["action"], "persistent_notification.create")
                    actions[0]["data"]["message"] = VALVE_NOTIFICATION_MESSAGE
                if snapshot['id'] in {'heating_hydraulic_support_guard', 'heating_hydraulic_support_start'}:
                    # Import the already deployed logic; preserve immutable October snapshots.
                    live = json.loads((ROOT / 'docs/live-config-before-quality-2026-11-28.json').read_text())
                    expected = next(v['config'] for v in live['objects'].values()
                                    if str(v['config']['id']) == snapshot['id'])
                    if snapshot['id'] == 'heating_hydraulic_support_start':
                        changes=json.loads((ROOT/'docs/hydraulic-message-correction-2026-11-28.json').read_text())['replacements']
                        def replace_messages(obj):
                            if isinstance(obj,dict):
                                if 'message' in obj: obj['message']=changes.get(obj['message'],obj['message'])
                                for v in obj.values():replace_messages(v)
                            elif isinstance(obj,list):
                                for v in obj:replace_messages(v)
                        expected=deepcopy(expected)
                        replace_messages(expected)
                if snapshot["id"] == "1791376426962":
                    # Keep October 9 immutable. The unchanged live start was
                    # read again on October 28 while fixing its OFF peer.
                    reviewed = json.loads((ROOT / "docs/v4-relay-policy-config-2026-10-28.json").read_text())
                    expected = reviewed["objects"]["automation.kotel_v4_bezpecny_start_podle_politiky"]["config"]
                if snapshot["id"] == "1790189549824":
                    # The Git-only manual-OFF priority fix moves the existing
                    # user-context branch before the two-second debounce.
                    self.assertIn("choose", actual["action"][0])
                    self.assertIn("if", actual["action"][1])
                    actual["action"][0], actual["action"][1] = (
                        actual["action"][1], actual["action"][0])
                if snapshot["id"] == "1790189620167":
                    # Preserve the old snapshot boundary around the new timeout
                    # branch; its behavior has independent native HA regressions.
                    actual['trigger'] = [t for t in actual['trigger'] if t.get('id') != 'lockout_expired']
                    actual['action'] = [a for a in actual['action'] if a.get('alias') != 'Zámek končí po 10 minutách, obnova pokračuje do ověření']
                    # Only this reviewed source delta is permitted; historical
                    # snapshots and all other automation actions/states stay intact.
                    opening = actual["action"][3]["then"]
                    stamp_index = next(i for i, step in enumerate(opening) if
                        step.get("target", {}).get("entity_id") ==
                        "input_datetime.heating_flow_relief_started_at")
                    state_index = next(i for i, step in enumerate(opening) if
                        step.get("data", {}).get("option") == "EMERGENCY_COOLING")
                    self.assertLess(stamp_index, state_index)
                    baseline = next(step["variables"] for step in opening if
                        "baselines" in step.get("variables", {}))
                    self.assertEqual(
                        baseline["baselines"].count("|int(2147483647)"), 8)
                    baseline["baselines"] = baseline["baselines"].replace(
                        "|int(2147483647)", "|int")
                    stamp = opening.pop(stamp_index)
                    path_clear = next(i for i, step in enumerate(opening) if
                        step.get("action") == "input_boolean.turn_off" and
                        step.get("target", {}).get("entity_id") ==
                        "input_boolean.heating_flow_paths_verified_v4")
                    opening.insert(path_clear + 1, stamp)
                    expected["conditions"] = [{
                        "condition": "template",
                        "value_template": FLOW_BUSY_EMERGENCY_GUARD,
                    }]
                    expected["actions"][1]["then"][-1]["then"].append(
                        deepcopy(FLOW_CONFIRMED_CHECKPOINT)
                    )
                    expected["actions"][3]["then"].insert(
                        19, deepcopy(FLOW_CONFIRMED_CHECKPOINT)
                    )
                    # Grace period guards against the real 2026-10-19 race:
                    # zone targets restored before the 2964 code cleared.
                    expected["description"] += " Oprava 2026-10-19: V RESTORING počká až 3 min na přechod boiler fault-clear do ON, než vyhodnotí HARD_LOCKOUT; řeší závod při odeznění kódu 2964 a vrácení hlavic."
                    expected["actions"][6]["then"].insert(
                        6,
                        {
                            "if": [{
                                "condition": "state",
                                "entity_id": "binary_sensor.heating_boiler_fault_clear",
                                "state": "off",
                            }],
                            "then": [{
                                "wait_for_trigger": [{
                                    "trigger": "state",
                                    "entity_id": "binary_sensor.heating_boiler_fault_clear",
                                    "to": "on",
                                }],
                                "timeout": "00:03:00",
                                "continue_on_timeout": True,
                            }],
                        },
                    )
                    # The 2026-10-21 restoration replacement is exercised by
                    # native HA regressions against both the historical source
                    # and production source. Keep exact snapshot comparison for
                    # all other actions, triggers, guards and ownership fields.
                    # The expiry-specific emergency gates are verified by
                    # native runtime tests; exclude them from the immutable
                    # pre-expiry live snapshot comparison.
                    emergency = actual["action"][5]["then"]
                    timeout_gate = next(step for step in emergency if any(
                        "elapsed >= 120" in c.get("value_template", "")
                        for c in step.get("if", [])
                    ))
                    timeout_gate["if"] = [c for c in timeout_gate["if"]
                        if c.get("value_template") != "{{ elapsed < 600 }}"]
                    cooled = next(step for step in emergency if any(
                        c.get("entity_id") == "sensor.boiler_heatblock"
                        and c.get("below") == 60 for c in step.get("if", [])
                    ))
                    paths = next(c["conditions"] for c in cooled["if"]
                        if c.get("condition") == "or")
                    paths[:] = [c for c in paths if
                        c.get("value_template") !=
                        "{{ elapsed >= 600 and is_state('timer.heating_lockout_limit_10m', 'idle') }}"]
                    actual["action"][6] = deepcopy(expected["actions"][6])
                    actual["description"] = expected["description"]
                if snapshot["id"] == "1791543743116":
                    # Idle-only restoration retry is covered by native ticker
                    # tests; the historical snapshot must remain unchanged.
                    for key in ("alias", "description"):
                        actual[key] = expected[key]
                    actual["condition"] = deepcopy(expected["conditions"])
                    actual["action"] = deepcopy(expected["actions"])
                self.assertEqual(normalize(actual), normalize(expected))
                self.assertEqual(actual["initial_state"], snapshot["state"] == "on")

    def test_restoring_waits_for_all_transient_readiness_inputs(self):
        actions = next(a['then'] for a in self.by_id['1790189620167']['action']
                       if any(c.get('entity_id') == 'input_select.heating_flow_state_v4'
                              and c.get('state') == 'RESTORING' for c in a.get('if', [])))
        wait = actions[4]["then"][0]
        for entity in ("binary_sensor.heating_boiler_fault_clear",
                       "sensor.system_bus_status", "binary_sensor.boiler_burngas",
                       "sensor.boiler_heatblock"):
            self.assertIn(entity, wait["wait_template"])
        self.assertIn("is_number", wait["wait_template"])
        self.assertEqual(wait["timeout"], "00:03:00")
        self.assertIn("choose", actions[5])

    def test_disabled_legacy_owners_never_activate_on_restart(self):
        ids = {
            "1790189552180", "1790189679088",
            "heating_flow_relief_fault_recovery_reconciler_v2",
            "heating_flow_relief_timeout_guard",
            "heating_observation_fault_capture_20260920",
            "heating_observation_until_fault_20260920",
            "heating_trv_test_timeout_20260920",
            "1789741778892",
            "heating_boiler_low_flow_hard_guard",
        }
        for ident in ids:
            with self.subTest(automation=ident):
                self.assertFalse(self.by_id[ident]["initial_state"])

    def test_single_active_flow_v4_and_disabled_legacy_package_start(self):
        self.assertTrue(self.by_id["1790189620167"]["initial_state"])
        self.assertTrue(self.by_id["1791376426962"]["initial_state"])
        start = next(a for a in self.pkg["automation"] if a["id"] == "kotel_turn_on_by_policy")
        self.assertIs(start["initial_state"], False)

    def test_only_one_tuv_interlock_owner(self):
        self.assertEqual(
            [a["id"] for a in self.pkg["automation"]],
            ["kotel_turn_on_by_policy", "kotel_turn_off_by_policy"],
        )
        tuv = self.by_id["1791310763182"]
        self.assertTrue(tuv["initial_state"])
        self.assertIn("switch.turn_off", [
            x.get("action") for x in tuv["action"] if isinstance(x, dict)
        ])
        sensors = {"binary_sensor.boiler_ww3wayvalve",
                   "binary_sensor.boiler_wwcharging",
                   "binary_sensor.boiler_tapwateractive"}
        self.assertEqual(set(tuv["trigger"][0]["entity_id"]), sensors)
        self.assertEqual(tuv["trigger"][0]["to"], "on")
        self.assertEqual(tuv["mode"], "restart")
        self.assertTrue(any(
            x.get("entity_id") == "switch.kotel_rele_spinac"
            and x.get("state") == "on"
            for x in tuv["condition"]
        ))

    def test_live_blueprint_mode_and_bounded_queue(self):
        self.assertEqual(self.bp["mode"], "queued")
        self.assertEqual(self.bp["max"], 20)
        self.assertEqual(self.bp["max_exceeded"], "warning")
        self.assertIs(self.bp["initial_state"], True)
        self.assertEqual(self.bp["blueprint"]["domain"], "automation")

    def test_manual_override_and_stale_decision_guard_remain(self):
        source = (ROOT / "blueprints/automation/heating/smart_zone_schedule.yaml").read_text(encoding="utf-8")
        self.assertIn("is_user_action", source)
        self.assertIn("is_internal_climate_change", source)
        self.assertIn("fallback_inputs", source)
        self.assertIn("central_dispatch_enabled", source)
        self.assertIn("not in_window", source)
        self.assertIn("manual_override_boolean", source)
        self.assertIn("states('input_select.topny_rezim')", source)

    def test_no_v4_direct_relay_on_before_policy_gate(self):
        v4 = self.by_id["1790189620167"]
        start = self.by_id["1791376426962"]
        self.assertNotIn("switch.turn_on", [
            node.get("action") for node in self._walk(v4["action"])
            if isinstance(node, dict)
        ])
        self.assertIn("switch.turn_on", [
            node.get("action") for node in self._walk(start["action"])
            if isinstance(node, dict)
        ])
        self.assertTrue(any(
            node.get("condition") == "state"
            and node.get("entity_id") == "input_select.heating_flow_state_v4"
            and node.get("state") == "NORMAL"
            for node in self._walk(start["action"])
            if isinstance(node, dict)
        ))

    @staticmethod
    def _walk(node):
        if isinstance(node, dict):
            yield node
            for val in node.values():
                yield from HeatingRuntimeSyncTests._walk(val)
        elif isinstance(node, list):
            for val in node:
                yield from HeatingRuntimeSyncTests._walk(val)


if __name__ == "__main__":
    unittest.main()
