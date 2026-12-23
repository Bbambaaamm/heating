"""Run the staged thermostat package under real HA Core with fake I/O only."""
import asyncio
from copy import deepcopy
import unittest

from homeassistant.components.automation.config import PLATFORM_SCHEMA
import test_heating_runtime as runtime

PACKAGE = "profiles/thermostat/room_request.yaml"
ROOMS = [f"binary_sensor.{z}_potrebne_teplo" for z in runtime.ZONES]
RELAY = "switch.kotel_rele_spinac"
MASTER = "input_boolean.topny_system_enable"
SERVICE = "input_boolean.heating_service_mode"
MODE = "input_select.topny_rezim"
TELEMETRY = {
    "sensor.boiler_servicecodenumber": ["200", "2964", "2965", "2966", "2967", "203"],
    "sensor.system_bus_status": ["connected", "disconnected"],
    "sensor.boiler_heatblock": ["59", "72", "75"],
    "sensor.boiler_curflowtemp": ["20", "90"],
    **{f"binary_sensor.boiler_{n}": ["on", "off"] for n in
       ("burngas", "heatingpump", "ww3wayvalve", "wwcharging", "tapwateractive")},
    "binary_sensor.heating_boiler_fault_clear": ["off", "on"],
    "sensor.kotel_effective_on_delay_sec": ["120", "600"],
}


class ThermostatNative(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.h = runtime.HeatingRuntimeTests()
        async with asyncio.timeout(15):
            await self.h.asyncSetUp()
        self.addAsyncCleanup(self.h.asyncTearDown)
        self.h.set(SERVICE, "off")
        self.h.set(RELAY, "off")
        for room in ROOMS:
            self.h.set(room, "off")

    async def load(self, startup=False):
        rows = runtime.read(PACKAGE)["automation"]
        self.assertEqual(len(rows), 1)
        PLATFORM_SCHEMA(deepcopy(rows[0]))
        async with asyncio.timeout(15):
            await self.h.load_automations(deepcopy(rows), startup=startup)
        if startup:
            await self.h.hass.async_start()
        await self.settle()
        self.assertEqual(self.h.hass.states.async_all("automation")[0].state, "on")

    async def settle(self):
        async with asyncio.timeout(15):
            await self.h.hass.async_block_till_done()

    async def change(self, entity, value):
        self.h.set(entity, value)
        await self.settle()

    def check(self, relay, *expected):
        self.assertEqual(self.h.hass.states.get(RELAY).state, relay)
        self.assertEqual([(domain, action) for domain, action, _ in self.h.calls],
                         [("switch", "turn_" + v) for v in expected])
        for _, _, data in self.h.calls:
            self.assertIn(data.get("entity_id"), (RELAY, [RELAY]))
        self.h.calls.clear()

    async def test_first_and_last_room_shared_loss_and_recovery(self):
        await self.load()
        for room in ROOMS:
            await self.change(room, "on")
            self.check("on", "on")
            await self.change(room, "off")
            self.check("off", "off")
        for room in ROOMS:
            await self.change(room, "on")
        self.check("on", "on")
        for room in ROOMS[:-1]:
            await self.change(room, "unavailable")
        self.check("on")
        await self.change(ROOMS[-1], "unknown")
        self.check("off", "off")
        await self.change(ROOMS[-1], "off")
        self.check("off")
        await self.change(ROOMS[0], "on")
        self.check("on", "on")

    async def test_telemetry_silence_with_both_outputs_and_independent_changes(self):
        await self.load()
        for state in ("off", "on"):
            await self.change(ROOMS[0], state)
            self.check(state, *(["on"] if state == "on" else []))
            for entity, values in TELEMETRY.items():
                for v in [*values, "unknown", "unavailable"]:
                    await self.change(entity, v)
                    self.check(state)
        await self.change(ROOMS[0], "off")
        self.check("off", "off")

    async def test_reload_and_restart_use_snapshot_without_boiler_entities(self):
        self.h.set(ROOMS[2], "on")
        await self.load(startup=True)
        self.check("on", "on")
        self.h.hass.bus.async_fire("automation_reloaded")
        await self.settle()
        self.check("on")
        self.h.set(ROOMS[2], "on", friendly_name="Renamed")
        await self.settle()
        self.check("on")

    async def test_restart_no_demand_with_previous_on(self):
        self.h.set(RELAY, "on")
        for room in ROOMS:
            self.h.set(room, "unavailable")
        await self.load(startup=True)
        self.check("off", "off")

    async def test_mode_master_service_and_availability(self):
        await self.load()
        await self.change(ROOMS[0], "on")
        self.check("on", "on")
        for e, stop, go in ((MODE, "Off", "Boost"), (SERVICE, "on", "off"),
                            (MASTER, "off", "on"), (MODE, "unknown", "Eco"),
                            (SERVICE, "unavailable", "off"), (MASTER, "unknown", "on")):
            await self.change(e, stop)
            self.check("off", "off")
            await self.change(e, go)
            self.check("on", "on")
        await self.change(SERVICE, "on")
        await self.change(ROOMS[0], "off")
        await self.change(SERVICE, "off")
        self.check("off", "off")

    async def test_relay_return_does_not_replay_stale_requests(self):
        self.h.set(RELAY, "unavailable")
        await self.load()
        await self.change(ROOMS[0], "on")
        await self.change(ROOMS[0], "off")
        self.check("unavailable")
        await self.change(RELAY, "on")
        self.check("off", "off")
        await self.change(RELAY, "unknown")
        await self.change(ROOMS[1], "on")
        self.check("unknown")
        await self.change(RELAY, "off")
        self.check("on", "on")

    async def test_service_active_at_startup(self):
        self.h.set(SERVICE, "on")
        self.h.set(RELAY, "on")
        self.h.set(ROOMS[0], "on")
        await self.load(startup=True)
        self.check("off", "off")

    async def test_missing_entity_and_healthy_neighbour(self):
        self.h.hass.states.async_remove(ROOMS[0])
        await self.load()
        await self.change(ROOMS[-1], "on")
        self.check("on", "on")
        await self.change(ROOMS[-1], "off")
        self.check("off", "off")

    async def test_reload_reconciles_real_output_difference(self):
        self.h.set(ROOMS[1], "on")
        await self.load()
        self.h.hass.bus.async_fire("automation_reloaded")
        await self.settle()
        self.check("on", "on")
        await self.change(ROOMS[1], "off")
        self.check("off", "off")

    async def test_burst_and_out_of_order_ack_recheck_current_intent(self):
        await self.load()
        for room in ROOMS:
            self.h.set(room, "on")
        await self.settle()
        self.check("on", "on")
        for room in ROOMS:
            self.h.set(room, "off")
        await self.settle()
        self.check("off", "off")
        # A late ON report arrives after every request has ended.
        await self.change(RELAY, "on")
        self.check("off", "off")

    async def test_keep_operator_stop_during_reload_and_service_exit(self):
        self.h.set(MASTER, "off")
        self.h.set(SERVICE, "on")
        self.h.set(ROOMS[4], "on")
        await self.load(startup=True)
        self.check("off")
        await self.change(SERVICE, "off")
        self.h.hass.bus.async_fire("automation_reloaded")
        await self.settle()
        self.check("off")
