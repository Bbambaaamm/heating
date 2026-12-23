"""The isolated thermostat graph, on HA Core with fake devices only.

Never include the production packages, UI automations, global events or
scripts. The historical mixed-graph tests remain separate negative controls.
"""
import asyncio
from copy import deepcopy
from datetime import timedelta
import unittest

from homeassistant.core import Context
from homeassistant.util import dt as dt_util

import test_heating_runtime as runtime
from test_thermostat_profile_house_runtime import (
    ThermostatFixture, FLOW, SUPPORT, HALLS, MODE, MASTER, SERVICE, REQUESTS, RELAY,
)
from thermostat_simulation import trv_report

WINDOWS = "sensor.thermostat_room_windows"
BOOST = "binary_sensor.thermostat_room_boost"
DIRECTORY = runtime.ROOT / "profiles" / "thermostat"
EXPECTED = {"room_request", "room_schedule", "room_boost", "room_targets"}
TELEMETRY = {
    "sensor.boiler_servicecodenumber": ["2964", "2965", "2966", "2967", "unavailable", "200"],
    "sensor.boiler_curflowtemp": ["20", "90", "unknown"],
    "sensor.boiler_heatblock": ["72", "75", "unavailable"],
    "sensor.system_bus_status": ["connected", "disconnected", "unavailable"],
    "sensor.kotel_effective_on_delay_sec": ["600", "0"],
    **{f"binary_sensor.boiler_{n}": ["on", "off", "unavailable"] for n in
       ("burngas", "heatingpump", "ww3wayvalve", "wwcharging", "tapwateractive")},
    "switch.boiler_wwactivated": ["on", "off"],
    FLOW: ["NORMAL", "RESTORING", "HARD_LOCKOUT", "unknown"],
    SUPPORT: ["climate.1p_chodba", "climate.prizemi_chodba_zachod", "none"],
    "input_boolean.heating_startup_reconcile_guard": ["on", "off"],
    "input_boolean.heating_central_dispatch_enable": ["off", "on"],
    "binary_sensor.heating_boiler_fault_clear": ["off", "on"],
    "binary_sensor.kotel_boost_active": ["on", "off"],
    "binary_sensor.kotel_mode_off_block": ["on", "off"],
    "binary_sensor.kotel_chci_topit": ["on", "off"],
    "sensor.kotel_effective_min_active_zones": ["9", "2"],
}


class IndependentHouse(ThermostatFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.h.hass.services.async_remove("script", "heating_apply_zone_target")
        self.packages = {p.stem: runtime.read(p) for p in sorted(DIRECTORY.glob("*.yaml"))}
        self.assertEqual(set(self.packages), EXPECTED)
        self.h.set(WINDOWS, "ready", active_helpers=[
            f"input_boolean.{zone}_schedule_active" for zone in runtime.ZONES[2:]])
        self.h.set(BOOST, "off")

    async def load(self, *, previous=False, startup=False):
        if previous:
            for z, value in HALLS.items():
                self.h.set(f"input_number.{z}_last_comfort", str(value))
        rows = [deepcopy(row) for pkg in self.packages.values() for row in pkg["automation"]]
        self.assertEqual(len(set(row["id"] for row in rows)), 7)
        with self.assertNoLogs("homeassistant", level="ERROR"):
            await self.h.load_automations(rows, startup=startup)
            if startup:
                await self.h.hass.async_start()
            await self.settle()
        for row in self.h.hass.states.async_all("automation"):
            self.assertEqual(row.state, "on", row.entity_id)

    async def settle(self, event=None):
        await super().settle(event)
        # Core 2026.5 may return while callbacks from a nested TRV →
        # demand → relay → acknowledgement chain are still queued.
        # Drain those tasks without changing inputs or firing extra events.
        for _ in range(3):
            await asyncio.sleep(0.01)
            await super().settle()

    async def refresh_boost(self):
        src = self.packages["room_boost"]["template"][0]["binary_sensor"][0]
        self.assertTrue(self.h.render(src["availability"]))
        self.h.set(BOOST, "on" if self.h.render(src["state"]) else "off")
        await self.settle()

    async def mode(self, name):
        self.h.set(MODE, name)
        await self.settle()
        await self.refresh_boost()

    def no_high_writes(self):
        self.assertFalse([c for c in self.h.writes() if c[2]["temperature"] >= 29])

    async def test_real_snapshot_stale_comfort_not_replayed(self):
        self.h.set(SUPPORT, "climate.1p_chodba")
        await self.load(startup=True)
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")
        await self.mode("Auto")
        self.assertEqual(self.targets(), [15, 15, 15, 26, 22.5, 23, 15, 22])
        self.assertEqual(self.state(RELAY), "on")
        await self.mode("Boost")
        self.assertEqual(self.targets(), [17, 16.5, 15, 27, 23.5, 24, 15, 23])
        self.h.set("input_boolean.1p_chodba_manual_override", "on")
        self.h.set("timer.1p_chodba_manual_override", "active")
        await self.settle("automation_reloaded")
        self.assertEqual(self.targets()[6], 15)
        await self.mode("Eco")
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")
        self.assertFalse(self.h.writes("input_number", "set_value"))
        self.no_high_writes()

    async def test_no_diagnostic_edge_or_hidden_recompute(self):
        h = self.h
        await self.load(previous=True)
        for enabled in ("off", "on"):
            h.set(REQUESTS[0], enabled)
            await self.settle()
            before = list(h.calls)
            times = {e.entity_id: e.attributes.get("last_triggered") for e in h.hass.states.async_all("automation")}
            for entity, states in TELEMETRY.items():
                for state in states:
                    h.set(entity, state)
                    await self.settle()
                    self.assertEqual(self.state(RELAY), enabled, entity)
                    self.assertEqual(self.targets(), [15] * 8, entity)
            await self.settle("heating_reconcile_requested")
            self.assertEqual(h.calls, before)
            for e in h.hass.states.async_all("automation"):
                self.assertEqual(times[e.entity_id], e.attributes.get("last_triggered"), e.entity_id)
        self.assertEqual(self.state(MASTER), "on")
        self.assertEqual(self.state(SERVICE), "off")
        self.assertEqual(self.state(MODE), "Eco")

    async def test_flow_and_support_invariant_on_reload_and_boot(self):
        h = self.h
        h.set(SUPPORT, "climate.1p_chodba")
        h.set("binary_sensor.boiler_ww3wayvalve", "on")
        h.set("sensor.boiler_servicecodenumber", "2964")
        h.set("sensor.system_bus_status", "disconnected")
        h.set(REQUESTS[0], "on")
        await self.load(previous=True, startup=True)
        self.assertEqual(self.state(RELAY), "on")
        for flow in ["RESTORING", "NORMAL", "HARD_LOCKOUT", "unavailable"]:
            h.set(FLOW, flow)
            await self.settle("automation_reloaded")
            self.assertEqual(self.targets(), [15] * 8)
            self.assertEqual(self.state(RELAY), "on")
            self.assertFalse(h.writes())
        self.assertEqual([s for d, s, _ in h.calls if d == "switch"], ["turn_on"])
        h.set(REQUESTS[0], "unavailable")
        await self.settle()
        self.assertEqual(self.state(RELAY), "off")

    async def test_reconnect_and_late_report_never_become_comfort(self):
        h = self.h
        await self.load(previous=True)
        for zone, old in HALLS.items():
            head = "climate." + zone
            attrs = dict(h.hass.states.get(head).attributes, temperature=29)
            h.set(SUPPORT, head)
            h.set(head, "unavailable")
            await self.settle()
            h.set(SUPPORT, "none")
            h.hass.states.async_set(head, "heat", attrs, context=Context())
            await self.settle()
            self.assertEqual(h.hass.states.get(head).attributes["temperature"], 15)
            h.hass.states.async_set(head, "heat", attrs, context=Context())
            await self.settle()
        await asyncio.sleep(2.5)
        await self.settle()
        self.assertEqual(self.targets(), [15] * 8)
        self.assertFalse(h.writes("input_number", "set_value"))
        await self.mode("Auto")
        self.assertEqual(self.targets(), [15, 15, 21, 26, 22.5, 23, 21.5, 22])
        self.no_high_writes()

    async def test_user_choices_and_real_window_boundary(self):
        h = self.h
        await self.load(previous=True)
        h.set(WINDOWS, "ready", active_helpers=[])
        await self.mode("Auto")
        h.calls.clear()
        head = "climate.1p_chodba"
        attrs = dict(h.hass.states.get(head).attributes, temperature=22)
        h.hass.states.async_set(head, "heat", attrs, context=Context())
        await self.settle()
        self.assertEqual(float(self.state("input_number.1p_chodba_last_comfort")), 22)
        self.assertFalse(h.writes(), "No transient old or Eco command during manual edit")
        manual = "input_boolean.1p_chodba_manual_override"
        self.assertEqual(self.state(manual), "on")
        h.set(WINDOWS, "ready", active_helpers=["input_boolean.1p_jidelna_schedule_active"])
        await self.settle()
        self.assertEqual(self.state(manual), "on")
        h.set(WINDOWS, "ready", active_helpers=["input_boolean.1p_chodba_schedule_active"])
        await self.settle()
        self.assertEqual(self.state(manual), "off")
        self.assertEqual(self.targets()[6], 22)
        h.set(WINDOWS, "ready", active_helpers=[])
        await self.settle()
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")

    async def test_missing_comfort_no_device_fallback_and_boost_rounding(self):
        h = self.h
        h.set("input_number.1p_chodba_last_comfort", "unknown")
        h.set("input_number.prizemi_chodba_zachod_last_comfort", "27.8")
        h.set("climate.1p_chodba", "heat", temperature=28, current_temperature=19,
              min_temp=5, max_temp=35)
        await self.load()
        await self.mode("Boost")
        self.assertEqual(self.targets()[2], 15)
        self.assertEqual(self.targets()[6], 15)
        self.no_high_writes()

    async def test_no_stale_retry_after_new_user_choice(self):
        h = self.h
        h.set(WINDOWS, "ready", active_helpers=["input_boolean.1p_chodba_schedule_active"])
        h.set(SUPPORT, "climate.1p_chodba")
        writes = []

        async def late(call):
            writes.append(call.data["temperature"])
            if len(writes) == 1:
                h.set(SUPPORT, "none")
                h.set(FLOW, "RESTORING")
                h.set(MODE, "Eco")
                return
            await trv_report(h, call)

        h.hass.services.async_register("climate", "set_temperature", late)
        await self.load(previous=True)
        h.set(MODE, "Auto")
        await self.settle()
        self.assertEqual(writes, [21.5])
        self.assertEqual(self.targets(), [15] * 8)
        self.assertEqual(self.state(RELAY), "off")

    async def test_user_off_service_and_master_win(self):
        h = self.h
        await self.load(previous=True)
        h.set(REQUESTS[3], "on")
        await self.settle()
        self.assertEqual(self.state(RELAY), "on")
        for key, stop, resume in [(MODE, "Off", "Eco"), (SERVICE, "on", "off"), (MASTER, "off", "on")]:
            h.set(key, stop)
            await self.settle("automation_reloaded")
            self.assertEqual(self.state(RELAY), "off")
            h.set(key, resume)
            await self.settle()
            self.assertEqual(self.state(RELAY), "on")
        self.assertFalse(h.writes())

    async def test_schedule_template_rejects_non_scheduler_switch(self):
        h = self.h
        await self.load(previous=True)
        h.scheduler_rule("switch.renamed_calendar", zone="1p_chodba")
        h.scheduler_rule("switch.boiler_wwactivated", zone="1p_kuchyn")
        template = self.packages["room_schedule"]["template"][0]["sensor"][0]["attributes"]["active_helpers"]
        # The integration registry is the sole mocked lookup. The entire slot
        # validation, including support for renamed switches, runs in HA.
        registry = "integration_entities('scheduler')"
        self.assertEqual(template.count(registry), 1)
        expr = template.replace(registry, "['switch.renamed_calendar']")
        self.assertEqual(h.render(expr), ["input_boolean.1p_chodba_schedule_active"])
        for slot in (False, None, 0, 2, 4):
            h.scheduler_rule("switch.renamed_calendar", zone="1p_chodba", slot=slot)
            self.assertEqual(h.render(expr), [])

    async def test_automatic_end_of_boost(self):
        h = self.h
        await self.load(previous=True)
        await self.mode("Boost")
        self.assertEqual(self.targets(), [17, 16.5, 22, 27, 23.5, 24, 22.5, 23])
        deadline = dt_util.utcnow().replace(microsecond=0) + timedelta(seconds=3)
        h.set("input_text.boost_until_utc", deadline.isoformat())
        self.set_deadline(deadline)
        async with asyncio.timeout(8):
            while self.state(MODE) == "Boost":
                await asyncio.sleep(0.1)
        await self.settle()
        await self.refresh_boost()
        self.assertEqual(self.state(MODE), "Auto")
        self.assertEqual(self.targets(), [15, 15, 21, 26, 22.5, 23, 21.5, 22])
        self.no_high_writes()

    async def test_old_untagged_comfort_or_boost_cannot_reopen_manual(self):
        h = self.h
        h.set(WINDOWS, "ready", active_helpers=[])
        await self.load(previous=True)
        await self.mode("Auto")
        head = "climate.1p_chodba"
        for value in (21.5, 22.5):
            attrs = dict(h.hass.states.get(head).attributes, temperature=value)
            h.hass.states.async_set(head, "heat", attrs, context=Context())
            await self.settle()
            self.assertEqual(self.state("input_boolean.1p_chodba_manual_override"), "off")
            self.assertFalse(h.writes("input_number", "set_value"))
            await self.settle("automation_reloaded")
            self.assertEqual(self.targets(), [15] * 8)

    async def test_newer_comfort_wins_during_manual_capture(self):
        h = self.h
        h.set(WINDOWS, "ready", active_helpers=[])
        await self.load(previous=True)
        await self.mode("Auto")
        head = "climate.1p_chodba"
        helper = "input_number.1p_chodba_last_comfort"

        async def operator_edited_while_waiting(call):
            await h.service(call)
            h.set(helper, "20")

        h.hass.services.async_register("input_select", "select_option", operator_edited_while_waiting)
        h.hass.states.async_set(head, "heat", dict(h.hass.states.get(head).attributes, temperature=22),
                                context=Context())
        await self.settle()
        self.assertEqual(float(self.state(helper)), 20)
        self.assertEqual(self.state("input_boolean.1p_chodba_manual_override"), "off")
        self.assertEqual(self.targets(), [15] * 8)

    async def test_unacknowledged_zone_retries_once_without_support_or_flow(self):
        h = self.h
        h.set(WINDOWS, "ready", active_helpers=["input_boolean.1p_chodba_schedule_active"])
        seen = []

        async def lost_first(call):
            seen.append(call.data["temperature"])
            if len(seen) == 1:
                h.set(SUPPORT, "climate.1p_chodba")
                h.set(FLOW, "NORMAL")
                h.set("binary_sensor.boiler_ww3wayvalve", "on")
                return
            await trv_report(h, call)

        h.hass.services.async_register("climate", "set_temperature", lost_first)
        await self.load(previous=True)
        h.set(MODE, "Auto")
        await self.settle()
        self.assertEqual(seen, [21.5, 21.5])
        self.assertEqual(self.targets(), [15] * 6 + [21.5, 15])
        self.assertEqual(self.state(RELAY), "on")

    async def test_timed_manual_and_disabled_calendar(self):
        h = self.h
        await self.load(previous=True)
        h.set("timer.1p_chodba_manual_override", "active")
        h.set("input_boolean.1p_chodba_manual_override", "on")
        await self.settle()
        self.assertEqual(self.targets()[6], 21.5)
        h.set("timer.1p_chodba_manual_override", "idle")
        await self.settle()
        self.assertEqual(self.targets()[6], 15)
        h.set("input_boolean.schedule_enable_1p_chodba", "off")
        await self.mode("Boost")
        self.assertEqual(self.targets()[6], 15)
        self.no_high_writes()
