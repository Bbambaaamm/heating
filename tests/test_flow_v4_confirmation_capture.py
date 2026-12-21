"""Regression for a confirmation arriving while V4 cannot accept progress events.

The helper is evidence for one relief session, not a physical flow meter.
Only synthetic HA services are used; no device or real installation is accessed.
"""
import json
from pathlib import Path
import time
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
ID = "heating_v4_capture_path_confirmation"
FLOW = "input_select.heating_flow_state_v4"
LATCH = "input_boolean.heating_flow_paths_verified_v4"
CONFIRMED = "binary_sensor.heating_flow_relief_confirmed"
EPOCH = "input_datetime.heating_flow_relief_started_at"
BASELINE = "input_text.heating_flow_relief_state_v1"
RELAY = "switch.kotel_rele_spinac"


def source():
    return next(a for a in yaml.safe_load((ROOT / "automations.yaml").read_text())
                if a["id"] == ID)


class CaptureSourceTests(unittest.TestCase):
    def test_only_writes_evidence_not_relay_or_state_machine(self):
        cfg = source()
        self.assertEqual(cfg["action"], [
            {"action": "input_boolean.turn_on", "target": {"entity_id": LATCH}}
        ])
        self.assertEqual(cfg["mode"], "single")
        self.assertIn({"trigger": "state", "entity_id": CONFIRMED, "to": "on"},
                      cfg["trigger"])
        self.assertIn({"trigger": "time_pattern", "seconds": "/15"}, cfg["trigger"])

    def test_guards_emergency_active_session_and_current_evidence(self):
        cfg = source()
        conditions = {(c.get("entity_id"), c.get("state")) for c in cfg["condition"]}
        for pair in [(FLOW, "EMERGENCY_COOLING"), (LATCH, "off"), (RELAY, "off"),
                     (CONFIRMED, "on"), ("input_boolean.heating_flow_relief_mode", "on"),
                     ("input_boolean.heating_fault_recovery_pending", "on")]:
            self.assertIn(pair, conditions)
        template = next(c["value_template"] for c in cfg["condition"]
                        if c["condition"] == "template")
        for expression in ("snapshot[0] | float(0) == started", "snapshot[2] | length == 8",
                           "last_updated", "states(motor) | float(0) > baseline",
                           "ns.count >= 2"):
            self.assertIn(expression, template)


try:
    import homeassistant  # noqa: F401
except ImportError:
    runtime = None
else:
    import test_heating_runtime as runtime


@unittest.skipIf(runtime is None, "Native Home Assistant Core test dependency unavailable")
class CaptureRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = runtime.HeatingRuntimeTests()
        await self.h.asyncSetUp()
        self.epoch = int(time.time()) - 1
        self.h.set(EPOCH, "2026-12-21 17:00:00", timestamp=self.epoch)
        self.h.set(BASELINE, "v3:" + json.dumps([self.epoch, 1, [1000] * 8]))
        for entity, state in {
            FLOW: "EMERGENCY_COOLING", RELAY: "off", LATCH: "off", CONFIRMED: "off",
            "input_boolean.heating_flow_relief_mode": "on",
            "input_boolean.heating_fault_recovery_pending": "on",
        }.items():
            self.h.set(entity, state)
        for i, zone in enumerate(runtime.ZONES):
            self.h.set("climate." + zone, "heat", temperature=29)
            self.h.set("sensor." + zone + "_pocet_kroku_motoru",
                       "1100" if i < 2 else "1000")
        await self.h.load_automations([source()])

    async def asyncTearDown(self):
        await self.h.asyncTearDown()

    async def confirm(self):
        self.h.set(CONFIRMED, "on")
        await self.h.hass.async_block_till_done()

    def assert_latch(self, expected):
        self.assertEqual(self.h.hass.states.get(LATCH).state, expected)
        self.assertEqual(self.h.writes("switch", "turn_on"), [])
        self.assertEqual(self.h.writes("switch", "turn_off"), [])

    async def test_confirmation_during_busy_v4_is_captured(self):
        self.h.set("automation.topeni_flow_relief_pred_restartem_horaku",
                   "on", current=1)
        await self.confirm()
        self.assert_latch("on")
        self.h.set(CONFIRMED, "off")
        await self.h.hass.async_block_till_done()
        self.assert_latch("on")

    async def test_old_session_cannot_latch(self):
        self.h.set(BASELINE, "v3:" + json.dumps([self.epoch - 60, 1, [1000] * 8]))
        await self.confirm()
        self.assert_latch("off")

    async def test_one_path_is_insufficient_even_if_aggregate_claims_on(self):
        self.h.set("sensor." + runtime.ZONES[1] + "_pocet_kroku_motoru", "1000")
        await self.confirm()
        self.assert_latch("off")

    async def test_missing_motor_telemetry_is_not_confirmation(self):
        self.h.set("sensor." + runtime.ZONES[1] + "_pocet_kroku_motoru", "unknown")
        await self.confirm()
        self.assert_latch("off")

    async def test_normal_cannot_latch(self):
        self.h.set(FLOW, "NORMAL")
        await self.confirm()
        self.assert_latch("off")

    async def test_relay_on_cannot_latch(self):
        self.h.set(RELAY, "on")
        await self.confirm()
        self.assert_latch("off")


if __name__ == "__main__":
    unittest.main()
