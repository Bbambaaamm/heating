"""Actual HA automation engine; only simulated relay, TRVs and EMS inputs."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
import unittest

from homeassistant.components.automation.config import PLATFORM_SCHEMA
from homeassistant.util import dt as dt_util
from heating.analysis.ww_early_relief import build_candidate, EARLY, ENABLE, EPISODE, WW
import test_flow_v4_opening_runtime as opening
import test_heating_runtime as runtime

FLOW, RELAY, MASTER = opening.FLOW, opening.RELAY, opening.MASTER


class WWEarlyRuntimeTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUpBase = opening.FlowV4OpeningRuntimeTests.asyncSetUp
    asyncTearDown = opening.FlowV4OpeningRuntimeTests.asyncTearDown
    state = opening.FlowV4OpeningRuntimeTests.state

    async def asyncSetUp(self):
        await self.asyncSetUpBase()
        self.h.set(ENABLE, "on")
        self.h.set(EPISODE, "off")
        self.h.set("sensor.boiler_heatblock", "65")
        self.h.set("binary_sensor.boiler_burngas", "on")
        for entity in WW:
            self.h.set(entity, "off")
        self.source = deepcopy(next(a for a in runtime.read("automations.yaml")
                                    if str(a["id"]) == "1790189620167"))

    async def load(self, normal_start=False):
        cfg = deepcopy(runtime.read("docs/candidates/flow-v4-ww-early-relief.yaml"))
        self.assertEqual(cfg, build_candidate(self.source))
        PLATFORM_SCHEMA(deepcopy(cfg))
        def scale(node):
            if isinstance(node, dict):
                if node.get("delay") == {"seconds": 2}:
                    node["delay"] = {"milliseconds": 2}
                for value in node.values(): scale(value)
            elif isinstance(node, list):
                for value in node: scale(value)
        scale(cfg)
        configs = [cfg]
        if normal_start:
            start = deepcopy(next(a for a in runtime.read("automations.yaml")
                                  if str(a["id"]) == "1791376426962"))
            configs.append(start)
        await self.h.load_automations(configs)

    async def enter(self, block=False):
        if not block: self.release.set()
        await self.load()
        self.h.set(WW[0], "on")
        if block: await asyncio.wait_for(self.entered.wait(), 3)
        else: await self.h.hass.async_block_till_done()

    def assert_off(self):
        self.assertEqual(self.state(RELAY), "off")
        self.assertEqual(self.h.writes("switch", "turn_on"), [])

    async def test_warm_ww_opens_before_original_72_threshold_and_keeps_boiler_off(self):
        await self.enter()
        self.assertEqual(self.state(FLOW), "EMERGENCY_COOLING")
        self.assertEqual(self.state(EPISODE), "on")
        self.assertEqual(self.state(MASTER), "off")
        for z in runtime.ZONES:
            self.assertEqual(self.h.hass.states.get("climate."+z).attributes["temperature"], 29)
        self.assert_off()

    async def test_disabled_switch_or_absent_helper_cannot_activate_candidate(self):
        for value in ["off", "unknown"]:
            self.h.set(ENABLE, value)
            self.h.set(WW[0], "off")
            if not self.h.hass.states.async_all("automation"): await self.load()
            self.h.set(WW[0], "on")
            await self.h.hass.async_block_till_done()
            self.assertEqual(self.state(FLOW), "NORMAL")
            self.assertFalse(self.opening_calls)

    async def test_cold_or_unavailable_temperature_is_not_a_ww_trigger(self):
        await self.load()
        for value in ["30", "60", "unavailable"]:
            self.h.set(WW[0], "off")
            self.h.set("sensor.boiler_heatblock", value)
            self.h.set(WW[0], "on")
            await self.h.hass.async_block_till_done()
            self.assertEqual(self.state(FLOW), "NORMAL")
            self.assertFalse(self.opening_calls)

    async def test_disconnected_bus_or_service_mode_rejects_new_ww_entry(self):
        await self.load()
        for entity, value, reset in [("sensor.system_bus_status", "disconnected", "connected"),
                                      ("input_boolean.heating_service_mode", "on", "off")]:
            self.h.set(entity, value); self.h.set(WW[0], "on")
            await self.h.hass.async_block_till_done()
            self.assertEqual(self.state(FLOW), "NORMAL")
            self.h.set(WW[0], "off"); self.h.set(entity, reset)

    async def test_duplicate_ww_and_progress_do_not_cancel_opening(self):
        await self.enter(block=True)
        self.h.set(WW[1], "on"); self.h.set(WW[2], "on")
        self.h.hass.bus.async_fire("heating_flow_v4_reconcile")
        await asyncio.sleep(.04)
        self.assertFalse(self.cancelled.is_set())
        self.release.set(); await self.h.hass.async_block_till_done()
        self.assertEqual(sum(1 for s,e in self.opening_calls if s == "set_temperature"), 8)
        self.assert_off()

    async def test_actual_fault_still_preempts_a_busy_early_opening(self):
        await self.enter(block=True)
        self.h.set("binary_sensor.heating_boiler_fault_clear","off")
        self.h.set("sensor.boiler_servicecodenumber","2965")
        await asyncio.wait_for(self.cancelled.wait(),3)
        self.release.set(); await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW),"EMERGENCY_COOLING")
        self.assert_off()

    async def test_short_ww_end_and_early_temperature_dip_do_not_restore(self):
        await self.enter()
        self.h.set(WW[0], "off")
        self.h.set("binary_sensor.boiler_burngas", "off")
        self.h.set(opening.CONFIRMED, "on")
        self.h.set("sensor.boiler_heatblock", "55")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW), "EMERGENCY_COOLING")
        self.assertFalse(self.restore_called.is_set())
        self.assert_off()

    async def test_cooled_settled_episode_hands_back_to_existing_restore(self):
        await self.enter()
        self.h.set(WW[0], "off")
        self.h.set("binary_sensor.boiler_burngas", "off")
        self.h.set(opening.CONFIRMED, "on")
        ts=dt_util.utcnow().timestamp()-181
        self.h.set("input_datetime.heating_flow_relief_started_at", "2026-11-30 00:00:00", timestamp=ts)
        self.h.set("sensor.boiler_heatblock", "55")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW), "NORMAL")
        self.assertEqual(self.state(EPISODE), "off")
        self.assertTrue(self.restore_called.is_set())
        self.assert_off()

    async def test_unacknowledged_head_is_not_reported_as_confirmed_flow(self):
        self.h.ignore_temperature_entity = "climate.1p_kuchyn"
        await self.enter()
        self.assertEqual(self.h.hass.states.get("climate.1p_kuchyn").attributes["temperature"],18)
        self.assertEqual(self.h.hass.states.get("climate.1p_chodba").attributes["temperature"],29)
        self.assertEqual(self.state("input_boolean.heating_flow_paths_verified_v4"), "off")
        self.assert_off()

    async def test_open_heads_cannot_restart_normal_relay_owner_after_ww_ends(self):
        self.release.set(); await self.load(normal_start=True)
        self.h.set(WW[0], "on"); await self.h.hass.async_block_till_done()
        self.h.set(WW[0], "off")
        self.h.set("binary_sensor.kotel_should_be_on", "off")
        self.h.set("binary_sensor.kotel_should_be_on", "on")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW), "EMERGENCY_COOLING")
        self.assert_off()

    async def test_existing_fault_entry_works_when_early_feature_disabled(self):
        self.release.set(); self.h.set(ENABLE,"off")
        self.h.set("binary_sensor.boiler_burngas", "off")
        await self.load(); self.h.set("sensor.boiler_servicecodenumber","2964")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW), "EMERGENCY_COOLING")
        self.assertEqual(self.state(EPISODE), "off")
        self.assert_off()

    async def test_cooling_keeps_running_after_feature_is_disabled_mid_episode(self):
        await self.enter()
        self.h.set(ENABLE,"off"); self.h.set(WW[0],"off")
        self.h.set("binary_sensor.boiler_burngas","off")
        self.h.set("sensor.boiler_heatblock","55")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW),"EMERGENCY_COOLING")
        self.assert_off()

    async def test_ten_minute_historical_lock_is_not_extended_by_new_hold(self):
        await self.enter()
        self.h.set("binary_sensor.boiler_burngas","off"); self.h.set(WW[0],"off")
        self.h.set("sensor.boiler_heatblock","55")
        self.h.set("input_boolean.heating_flow_relief_lockout","on")
        self.h.set("input_datetime.heating_flow_relief_started_at","2026-11-30 00:00:00",timestamp=dt_util.utcnow().timestamp()-601)
        self.h.hass.bus.async_fire("heating_flow_v4_lockout_expired")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state("input_boolean.heating_flow_relief_lockout"),"off")
        self.assertEqual(self.state(FLOW),"NORMAL")
        self.assertEqual(self.state(EPISODE),"off")
        self.assert_off()

    async def test_real_restore_uses_current_manual_target_not_29_degree_snapshot(self):
        async def restore_real(call):
            self.h.set("automation.topeni_fail_safe_nedostatecny_prutok_kotlem","off",current=0)
            seq=deepcopy(runtime.read("scripts.yaml")["heating_restore_schedule_after_service"]["sequence"])
            def accelerate(obj):
                if isinstance(obj,dict):
                    if "delay" in obj:obj["delay"]={"milliseconds":2}
                    for value in obj.values():accelerate(value)
                elif isinstance(obj,list):
                    for value in obj:accelerate(value)
            accelerate(seq)
            await self.h.run_sequence(seq)
            self.restore_called.set()
        self.h.hass.services.async_register("script","heating_restore_schedule_after_service",restore_real)
        await self.enter()
        self.h.set("input_boolean.sklep_michal_manual_override","on")
        self.h.set("input_select.sklep_michal_manual_override_type","Do další změny rozvrhu")
        self.h.set("input_number.sklep_michal_last_comfort","22")
        self.h.set("sensor.heating_schedule_windows","ready",active_helpers=[])
        self.h.set("binary_sensor.boiler_burngas","off"); self.h.set("binary_sensor.boiler_heatingpump","off")
        self.h.set(WW[0],"off"); self.h.set(opening.CONFIRMED,"on")
        self.h.set("input_datetime.heating_flow_relief_started_at","2026-11-30 00:00:00",timestamp=dt_util.utcnow().timestamp()-181)
        self.h.set("sensor.boiler_heatblock","55")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(FLOW),"NORMAL")
        self.assertEqual(self.h.hass.states.get("climate.sklep_michal").attributes["temperature"],22)
        self.assertEqual(self.h.hass.states.get("climate.1p_kuchyn").attributes["temperature"],15)
        self.assert_off()

    async def test_restart_retains_early_episode_and_its_start_time(self):
        self.release.set()
        self.h.set(FLOW, "EMERGENCY_COOLING"); self.h.set(EPISODE,"on")
        self.h.set(MASTER,"off"); self.h.set(RELAY,"off")
        self.h.set("input_datetime.heating_flow_relief_started_at", "2026-11-30 00:00:00", timestamp=dt_util.utcnow().timestamp())
        await self.load(); self.h.hass.bus.async_fire("automation_reloaded")
        await self.h.hass.async_block_till_done()
        self.assertEqual(self.state(EPISODE), "on")
        self.assertEqual(self.state(FLOW), "EMERGENCY_COOLING")
        self.assert_off()
