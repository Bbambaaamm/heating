"""Historical HA schedule → room target → simulated TRV → isolated thermostat contact.

The scheduler's current slot and the TRV's response to a target are simulated.
The 21 °C comfort value is synthetic, not a reading or a live setting.
The window template, helper synchronization, schedule blueprints and thermostat
run from project sources. No connection to an installation or actual hardware.
"""
import asyncio
import unittest

import test_heating_runtime as runtime
from thermostat_simulation import install_trvs, load_legacy_comparison, schedules

ZONE = "1p_chodba"
CLIMATE = f"climate.{ZONE}"
WINDOW = f"input_boolean.{ZONE}_schedule_active"
REQUEST = f"binary_sensor.{ZONE}_potrebne_teplo"
RELAY = "switch.kotel_rele_spinac"
WINDOWS = "sensor.heating_schedule_windows"


class ThermostatCalendar(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = runtime.HeatingRuntimeTests()
        await self.h.asyncSetUp()
        self.addAsyncCleanup(self.h.asyncTearDown)
        self.h.set(RELAY, "off")
        self.h.set("input_boolean.heating_service_mode", "off")
        self.h.set(f"input_number.{ZONE}_last_comfort", "21")
        for zone in runtime.ZONES:
            self.h.set(f"climate.{zone}", "heat", temperature=15, current_temperature=19,
                       min_temp=5, max_temp=30)
            self.h.set(f"input_boolean.{zone}_schedule_active", "off")
            self.h.set(f"binary_sensor.{zone}_potrebne_teplo", "off")
        self.h.scheduler_rule(zone=ZONE, slot=0)
        self.assertEqual(self.h.rendered_schedule_windows(), [])
        self.h.set(WINDOWS, "ready", active_helpers=[])
        install_trvs(self.h)

    async def exercise_window(self, *, dispatch):
        h = self.h
        h.set("input_boolean.heating_central_dispatch_enable", "on" if dispatch else "off")
        await load_legacy_comparison(h, extra_rows=schedules(h), dispatch=dispatch)
        self.assertEqual(h.hass.states.get(RELAY).state, "off")
        for slot, expected, target in [(1, "on", 21), (2, "off", 15)]:
            # The Scheduler switch stays enabled on both sides of the boundary.
            h.scheduler_rule(zone=ZONE, slot=slot)
            windows = h.rendered_schedule_windows()
            self.assertEqual(windows, [WINDOW] if expected == "on" else [])
            h.set(WINDOWS, "ready", active_helpers=windows)
            async with asyncio.timeout(12):
                # Some older HA releases return before the nested TRV →
                # request → contact callbacks have all run. Await the actual
                # reported contact, without firing any additional trigger.
                await h.hass.async_block_till_done()
                for _ in range(100):
                    if h.hass.states.get(RELAY).state == expected:
                        break
                    await asyncio.sleep(0.01)
                await h.hass.async_block_till_done()
            for entity in (WINDOW, REQUEST, RELAY):
                self.assertEqual(h.hass.states.get(entity).state, expected, entity)
            self.assertEqual(h.hass.states.get(CLIMATE).attributes["temperature"], target)
            for zone in runtime.ZONES:
                if zone != ZONE:
                    self.assertEqual(h.hass.states.get(f"climate.{zone}").attributes["temperature"], 15)
        # Catch even a short-lived 29 °C override or extra relay transition.
        self.assertEqual([data["temperature"] for _, _, data in h.writes()], [21, 15])
        self.assertEqual([service for domain, service, _ in h.calls if domain == "switch"],
                         ["turn_on", "turn_off"])

    async def test_hallway_schedule_with_central_dispatch(self):
        await self.exercise_window(dispatch=True)

    async def test_hallway_schedule_with_blueprint_fallback(self):
        await self.exercise_window(dispatch=False)
