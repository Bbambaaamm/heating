"""Integration checks for the thermostat cutover, with fake HA devices only."""
import asyncio
import json
import unittest
from pathlib import Path

import yaml

from test_thermostat_profile_house_runtime import (
    ThermostatFixture, RELAY, MODE, MASTER, SERVICE, REQUESTS,
)
from test_thermostat_profile_isolation_runtime import WINDOWS, BOOST

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "releases" / "thermostat-188"


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def package_files():
    return [read(path) for path in sorted((OUT / "heating").rglob("*.yaml"))]


def new_rows():
    return read(OUT / "thermostat-automations.yaml")


class ReleaseStructure(unittest.TestCase):
    def test_exact_profile_and_retired_writers(self):
        source = [read(p) for p in sorted((ROOT / "profiles" / "thermostat").glob("*.yaml"))]
        self.assertEqual(new_rows(), [a for p in source for a in p["automation"]])
        self.assertEqual(len({a["id"] for a in new_rows()}), 7)
        packages = package_files()
        templates = [tpl for p in packages for tpl in p.get("template", [])]
        for p in source:
            for tpl in p.get("template", []):
                self.assertIn(tpl, templates)
        retired = json.loads((OUT / "retired-ids.json").read_text())
        self.assertEqual(len(set(retired)), 26)
        self.assertTrue({"1791310763182", "1791376426962", "heating_v4_relay_lockout_guard",
                         "1790189620167", "heating_service_mode_guard"} <= set(retired))
        self.assertEqual(read(OUT / "scripts.yaml"), {})
        for pkg in packages:
            self.assertNotIn("heating_apply_zone_target", pkg.get("script", {}))
            for row in pkg.get("automation", []):
                for op in ("switch.turn_", "climate.set_", "automation.trigger",
                           "script.heating_apply_zone_target", "heating_reconcile_requested"):
                    self.assertNotIn(op, str(row))


class ReleaseRuntime(ThermostatFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        h = self.h
        h.hass.services.async_remove("script", "heating_apply_zone_target")
        h.set(WINDOWS, "ready", active_helpers=[])
        h.set(BOOST, "off")
        eco = next(a for a in read(ROOT / "automations.yaml") if a["id"] == "1790499117545")
        extra = [a for p in package_files() for a in p.get("automation", [])
                 if a["id"] in {"heating_auto_apply_on", "heating_sync_schedule_helpers"}]
        self.assertEqual(len(extra), 2)
        with self.assertNoLogs("homeassistant", level="ERROR"):
            await h.load_automations(new_rows() + extra + [eco])
            await self.settle("automation_reloaded")

    async def test_boost_button_clears_on_manual_mode_selection(self):
        for mode in ("Auto", "Eco"):
            self.h.set("input_boolean.boost_now", "on")
            await self.settle()
            self.h.set(MODE, mode)
            await self.settle()
            self.assertEqual(self.state("input_boolean.boost_now"), "off")
            self.assertEqual(self.state(MODE), mode)
            self.assertEqual(self.state(MASTER), "on")

    async def test_live_request_reload_and_telemetry_independence(self):
        h = self.h
        h.set(REQUESTS[1], "on")
        h.set(REQUESTS[3], "on")
        await self.settle()
        self.assertEqual(self.state(RELAY), "on")
        h.set(REQUESTS[1], "unavailable")
        await self.settle()
        before = list(h.calls)
        for key, value in [("binary_sensor.boiler_ww3wayvalve", "on"),
                           ("binary_sensor.boiler_wwcharging", "on"),
                           ("sensor.boiler_servicecodenumber", "2964"),
                           ("sensor.system_bus_status", "disconnected"),
                           ("binary_sensor.heating_valve_1p_jidelna_alive", "off"),
                           ("sensor.heating_valves_unhealthy_count", "1"),
                           ("binary_sensor.heating_valves_all_healthy", "off")]:
            h.set(key, value)
            await self.settle()
        self.assertEqual(h.calls, before)
        self.assertEqual(self.state(RELAY), "on")
        h.set(REQUESTS[3], "off")
        await self.settle()
        self.assertEqual(self.state(RELAY), "off")
        h.set(SERVICE, "on")
        h.set(REQUESTS[1], "on")
        await self.settle("automation_reloaded")
        self.assertEqual(self.state(RELAY), "off")
