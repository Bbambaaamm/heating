"""Integration and counterexamples for #188, using only fake hardware.

Inputs follow the 2026-12-23 local snapshot (comfort, windows and limits).
19 °C and immediate binary demand are artificial. The previous hallway values
are a comparison only. Tests named 'exposes' reproduce defects in the current
combination, not acceptance criteria for deployment. Convert them to regression
checks when the zone logic changes.
"""
import asyncio
import unittest

from homeassistant.core import Context
import test_heating_runtime as runtime
from thermostat_simulation import install_trvs, load_profile, schedules

MODE = "input_select.topny_rezim"
SERVICE = "input_boolean.heating_service_mode"
MASTER = "input_boolean.topny_system_enable"
RELAY = "switch.kotel_rele_spinac"
SUPPORT = "input_select.topeni_hydraulicka_podpurna_zona"
FLOW = "input_select.heating_flow_state_v4"
WINDOWS = "sensor.heating_schedule_windows"
HALLS = {"prizemi_chodba_zachod": 21, "1p_chodba": 21.5}
COMFORT = dict(zip(runtime.ZONES, [16, 15.5, 29, 26, 22.5, 23, 29, 22], strict=True))
REQUESTS = [f"binary_sensor.{z}_potrebne_teplo" for z in runtime.ZONES]


class ThermostatHouse(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        h = self.h = runtime.HeatingRuntimeTests()
        await h.asyncSetUp()
        self.addAsyncCleanup(h.asyncTearDown)
        h.set(MODE, "Eco")
        h.set(SERVICE, "off")
        h.set(RELAY, "off")
        h.set(SUPPORT, "none")
        h.set(FLOW, "NORMAL")
        active = []
        for i, z in enumerate(runtime.ZONES):
            h.set(f"input_number.{z}_last_comfort", str(COMFORT[z]))
            h.set(f"climate.{z}", "heat", temperature=15, current_temperature=19,
                  min_temp=10 if i == 1 else 5, max_temp=29 if i == 1 else 35)
            h.set(REQUESTS[i], "off")
            window = f"input_boolean.{z}_schedule_active"
            h.set(window, "on" if i >= 2 else "off")
            if i >= 2:
                active.append(window)
        h.set(WINDOWS, "ready", active_helpers=active)
        install_trvs(h)

    async def load(self, *, previous=False, startup=False):
        if previous:
            for z, value in HALLS.items():
                self.h.set(f"input_number.{z}_last_comfort", str(value))
        await load_profile(self.h, extra_rows=schedules(self.h, full=True), startup=startup)
        self.assertEqual(len(self.h.hass.states.async_all("automation")), 20)

    def state(self, name):
        return self.h.hass.states.get(name).state

    def targets(self):
        return [self.h.hass.states.get(f"climate.{z}").attributes["temperature"]
                for z in runtime.ZONES]

    async def settle(self, event=None):
        if event:
            self.h.hass.bus.async_fire(event)
        async with asyncio.timeout(15):
            await self.h.hass.async_block_till_done()

    async def mode(self, name):
        self.h.set(MODE, name)
        await self.settle()
        template = runtime.read(runtime.BOOST)["template"][0]["binary_sensor"][0]
        self.assertTrue(self.h.render(template["availability"]))
        boost = self.h.render(template["state"])
        self.assertEqual(boost, name == "Boost")
        self.h.set("binary_sensor.kotel_boost_active", "on" if boost else "off")
        await self.settle("heating_reconcile_requested")

    async def test_exposes_stored_hallways_in_auto_and_boost(self):
        await self.load(startup=True)
        self.assertEqual(self.state("input_boolean.heating_startup_reconcile_guard"), "off")
        self.assertTrue(any(c[2].get("entity_id") in ("input_boolean.heating_startup_reconcile_guard",
                                                     ["input_boolean.heating_startup_reconcile_guard"])
                            for c in self.h.writes("input_boolean", "turn_on")))
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")
        await self.mode("Auto")
        self.assertEqual(self.targets(), [15, 15, 29, 26, 22.5, 23, 29, 22])
        self.assertEqual(self.state(RELAY), "on")
        await self.mode("Boost")
        self.assertEqual(self.targets(), [17, 16.5, 30, 27, 23.5, 24, 30, 23])
        self.assertTrue(self.h.writes("input_datetime", "set_datetime"))

    async def test_previous_values_manual_priority_and_disabled_room(self):
        await self.load(previous=True)
        await self.mode("Auto")
        self.assertEqual(self.targets(), [15, 15, 21, 26, 22.5, 23, 21.5, 22])
        await self.mode("Boost")
        self.assertEqual(self.targets(), [17, 16.5, 22, 27, 23.5, 24, 22.5, 23])
        await self.mode("Eco")
        self.assertEqual(self.targets(), [15] * 8)
        self.h.set("timer.1p_chodba_manual_override", "active")
        self.h.set("input_boolean.1p_chodba_manual_override", "on")
        await self.settle("heating_reconcile_requested")
        self.assertEqual(self.targets(), [15] * 6 + [21.5, 15])
        self.assertEqual(self.state(RELAY), "on")
        self.h.set("input_boolean.schedule_enable_1p_chodba", "off")
        await self.settle("heating_reconcile_requested")
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")
        self.assertFalse(any(c[2]["temperature"] >= 29 for c in self.h.writes()))

    async def test_no_boiler_event_writes_and_real_request_loss_recovery(self):
        await self.load(previous=True)
        h = self.h
        for request in REQUESTS[:2]:
            h.set(request, "on")
        await self.settle()
        self.assertEqual(self.state(RELAY), "on")
        for demand in ("on", "off"):
            before = list(h.calls)
            for code in ("2964", "2965", "2966", "2967", "unavailable", "200"):
                h.set("sensor.boiler_servicecodenumber", code)
                h.set("sensor.system_bus_status", "connected" if code == "200" else "disconnected")
                h.set("sensor.boiler_curflowtemp", "20" if code == "200" else "85")
                for name in ("burngas", "heatingpump", "ww3wayvalve", "wwcharging", "tapwateractive"):
                    h.set("binary_sensor.boiler_" + name, "on" if code == "2964" else "off")
                await self.settle()
                self.assertEqual(self.state(RELAY), demand)
                self.assertEqual(h.calls, before)
            h.set(REQUESTS[0], "unavailable")
            await self.settle()
            self.assertEqual(self.state(RELAY), demand)
            for request in REQUESTS[1:]:
                h.set(request, "unavailable")
            await self.settle()
            self.assertEqual(self.state(RELAY), "off")
        h.set(RELAY, "unavailable")
        h.set(REQUESTS[-1], "on")
        await self.settle()
        self.assertEqual(self.state(RELAY), "unavailable")
        h.set(RELAY, "off")
        await self.settle()
        self.assertEqual(self.state(RELAY), "on")
        for key, stop, resume in [(MODE, "Off", "Eco"), (SERVICE, "on", "off"), (MASTER, "off", "on")]:
            h.set(key, stop)
            await self.settle("automation_reloaded")
            self.assertEqual(self.state(RELAY), "off")
            h.set(key, resume)
            await self.settle()
            self.assertEqual(self.state(RELAY), "on")

    async def test_exposes_indirect_flow_dependency_even_in_eco(self):
        self.h.set(SUPPORT, "climate.1p_chodba")
        await self.load(previous=True)
        await self.settle("heating_reconcile_requested")
        self.assertEqual(self.targets(), [15] * 6 + [29, 15])
        self.assertEqual(self.state(REQUESTS[6]), "on")
        self.assertEqual(self.state(RELAY), "on")
        self.h.set(FLOW, "RESTORING")
        await self.settle("heating_reconcile_requested")
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")

    async def test_exposes_reconnect_after_support_cleared_in_both_halls(self):
        h = self.h
        # Replay the ingest stage before the central correction. Check the
        # selected control first, then the same report after deselection.
        for zone, old in HALLS.items():
            climate = f"climate.{zone}"
            helper = f"input_number.{zone}_last_comfort"
            h.set(helper, str(old))
            spec = next(a["use_blueprint"] for a in runtime.read("automations.yaml")
                        if a.get("use_blueprint", {}).get("input", {}).get("climate_entity") == climate)
            row = h.expanded_blueprint("smart_zone_schedule", spec["input"])
            attrs = dict(h.hass.states.get(climate).attributes, temperature=29)
            for selected, stored in [(climate, old), ("none", 29)]:
                h.set(SUPPORT, selected)
                h.set(climate, "unavailable")
                before = h.hass.states.get(climate)
                h.hass.states.async_set(climate, "heat", attrs, context=Context())
                await h.run_automation(row, {"trigger": {"platform": "state", "entity_id": climate,
                                          "from_state": before, "to_state": h.hass.states.get(climate)},
                                          "this": {"entity_id": "automation.test"}})
                self.assertEqual(float(self.state(helper)), stored)
                self.assertEqual(self.state(f"input_boolean.{zone}_manual_override"), "off")
        await self.load()
        await self.settle("heating_reconcile_requested")
        self.assertEqual(self.targets(), [15] * 8)
        for z in HALLS:
            self.assertEqual(float(self.state(f"input_number.{z}_last_comfort")), 29)
        await self.mode("Auto")
        self.assertEqual(self.targets(), [15, 15, 29, 26, 22.5, 23, 29, 22])
