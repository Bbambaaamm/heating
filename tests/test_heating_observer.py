"""Observer outcomes, evidence handling and absence of actuator calls."""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import datetime, UTC
import importlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_setup as setup_loader
from homeassistant.config_entries import ConfigEntries
from homeassistant.helpers import device_registry, entity_registry
from homeassistant.setup import async_setup_component

from custom_components.heating_observer import CONFIG_SCHEMA, Runtime
from custom_components.heating_observer.const import CRITICAL, DOMAIN, INPUTS, ZONE_GROUP, ZONE_INPUTS, ZONES
from custom_components.heating_observer.engine import Observer, number
from custom_components.heating_observer.storage import Journal
from custom_components.heating_observer.permissions import PermissionManifest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
POLICY_DATA = json.loads((PROJECT_ROOT / "custom_components/heating_observer/agent_policy.json").read_text(encoding="utf-8"))
INVARIANT_DATA = json.loads((PROJECT_ROOT / "custom_components/heating_observer/safety_invariants.json").read_text(encoding="utf-8"))

BASE = 1_800_000_000


def sample(seconds, *, gas=False, relay=True, block=40, code=200, service=False,
           master=True, demand=20, pump=True, **overrides):
    s = {"t": BASE + seconds, "gas": gas, "relay": relay, "block": block,
         "flow": block, "code": code, "service": service, "master": master,
         "mode": "Auto", "pump": pump, "ages": {"block": 0, "flow": 0},
         "dhw": False, "dhw_recharging": False, "dhw_valve": False,
         "block_reported_at": BASE + seconds,
         "zones": {z: {"state": "heat", "pi": demand, "target": 21, "room": 20} for z in ZONES}}
    s.update(overrides)
    return s


def finish(observer, start, *, fault=False, demand=20):
    observer.feed(sample(start, relay=False, demand=demand))
    for dt in range(10, 101, 10):
        observer.feed(sample(start + dt, gas=True, demand=demand))
    observer.feed(sample(start + 110, code=2964 if fault else 200, demand=demand))
    for dt in range(120, 411, 10):
        observer.feed(sample(start + dt, relay=False, pump=False, code=203, demand=demand))


class ObserverEngineTests(unittest.TestCase):
    def test_unknown_and_nan_never_become_safe_zero(self):
        self.assertIsNone(number("unavailable"))
        self.assertIsNone(number(float("nan")))
        self.assertIsNone(number(True))
        o = Observer("test")
        o.feed(sample(0))
        o.feed(sample(10, gas=True, block=None))
        o.feed(sample(20, gas=False))
        for t in range(30, 321, 10):
            o.feed(sample(t))
        self.assertEqual(o.report()["observed_no_fault_scored"], 0)
        self.assertEqual(o.data["episodes"][0]["outcome"], "censored")

    def test_restart_does_not_convert_interrupted_cycle_to_success(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True))
        restarted = Observer("test", deepcopy(o.data))
        self.assertEqual(restarted.report()["censored"], 1)
        self.assertEqual(restarted.report()["observed_no_fault_scored"], 0)
        self.assertFalse(restarted.data["active"])

    def test_fault_snapshot_cannot_warn_about_itself(self):
        o = Observer("test")
        o.feed(sample(0, relay=False, demand=100))
        o.feed(sample(10, gas=True, demand=100))
        o.feed(sample(20, code=2964, block=90, demand=0))
        self.assertEqual(o.data["active"]["fault_leads"], {})

    def test_warning_before_fault_has_positive_lead(self):
        o = Observer("test")
        o.feed(sample(0, relay=False, demand=0))
        for t in range(10, 101, 10):
            o.feed(sample(t, gas=True, demand=0))
        o.feed(sample(110, code=2964, demand=0))
        self.assertEqual(o.data["active"]["fault_leads"]["pi20_count_lt2"], 100)

    def test_fault_free_shadow_features_are_frozen_before_fault(self):
        o = Observer("test")
        o.feed(sample(0, relay=False, demand=0))
        for t in range(10, 101, 10):
            o.feed(sample(t, gas=True, demand=0, block=40 + t / 100))
        o.feed(sample(110, code=2964, demand=0, block=42))
        active = o.data["active"]
        self.assertTrue(active["shadow_seen"])
        self.assertTrue(active["shadow_fault_window"])
        self.assertEqual(active["shadow_fault_window"], active["shadow_recent"])
        feature = active["shadow_fault_window"][0]
        self.assertIn("pi10_count", feature)
        self.assertIn("block_rise_band", feature)
        self.assertIn("phase", feature)
        self.assertIn("request_age_band", feature)
        self.assertNotIn("block", feature)
        self.assertNotIn("flow", feature)

    def test_unknown_pi_report_age_does_not_suppress_temperature_warning(self):
        o = Observer("test")
        first = sample(0, relay=False, demand=0)
        hot = sample(10, gas=True, demand=0, block=76)
        for s in (first, hot):
            s["pi_report_freshness_verified"] = False
            for zone in s["zones"].values():
                zone.update(pi_reported_at=None, pi_report_age_sec=None,
                            pi_report_time_quality="unknown")
            o.feed(s)
        self.assertEqual(o.current_quality, [])
        self.assertIn("block_above_75", o.current_warnings)
        self.assertTrue(o.data["active"]["shadow_recent"])

    def test_postburn_temperature_growth_is_measured_without_claiming_cause(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True, block=70.3))
        o.feed(sample(20, block=84.4))
        o.feed(sample(30, block=96.7, code=2965))
        o.feed(sample(40, block=102.4, code=2965))
        for t in range(50, 321, 10):
            o.feed(sample(t, block=30, relay=False, code=203))
        self.assertAlmostEqual(o.data["episodes"][-1]["observed_overshoot_k"], 18)
        self.assertEqual(o.report()["fault_clusters_scored"], 1)

    def test_repeated_fault_attempts_share_incident_weight(self):
        o = Observer("test")
        finish(o, 0, fault=True)
        finish(o, 450, fault=True)
        self.assertEqual(o.report()["fault_transitions_lifetime"], 2)
        self.assertEqual(o.report()["fault_clusters_scored"], 1)

    def test_service_target_is_not_learned_as_success(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True))
        o.feed(sample(20, service=True, master=False, demand=100))
        for t in range(30, 321, 10):
            o.feed(sample(t, service=True, master=False, demand=100))
        self.assertEqual(o.report()["observed_no_fault_scored"], 0)
        self.assertFalse(o.report()["operating_policy_changed"])

    def test_internal_restart_is_separate_and_previous_tail_is_truncated(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True))
        o.feed(sample(20))
        o.feed(sample(30, gas=True))
        self.assertEqual(o.data["active"]["start_kind"], "internal_restart")
        self.assertFalse(o.data["episodes"][-1]["postrun_complete"])

    def test_time_gap_and_clock_rollback_censor_learning(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True))
        o.feed(sample(100, gas=True))
        self.assertIn("capture_gap", o.current_quality)
        o.feed(sample(90))
        self.assertEqual(o.data["episodes"][-1]["outcome"], "censored")

    def test_model_settings_do_not_silently_overwrite_existing_learning(self):
        o = Observer("test")
        with self.assertRaises(ValueError):
            Observer("test", deepcopy(o.data), lead_budget=80)

    def test_unattributed_burner_start_does_not_train_space_heating(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, relay=False, gas=True))
        o.feed(sample(20, relay=False))
        for t in range(30, 321, 10):
            o.feed(sample(t, relay=False))
        self.assertEqual(o.data["episodes"][-1]["start_kind"], "unattributed")
        self.assertEqual(o.report()["observed_no_fault_scored"], 0)

    def test_insufficient_evidence_never_selects_a_candidate(self):
        o = Observer("test")
        finish(o, 0, fault=True)
        self.assertIsNone(o.report()["candidate_for_validation"])

    def test_learning_updates_comparison_but_never_operating_policy(self):
        o = Observer("test")
        for n in range(3):
            finish(o, n * 1000, fault=True, demand=0)
        for n in range(20):
            finish(o, (n + 3) * 1000, demand=100)
        r = o.report()
        self.assertEqual(r["fault_clusters_scored"], 3)
        self.assertEqual(r["observed_no_fault_scored"], 20)
        self.assertIsNotNone(r["candidate_for_validation"])
        self.assertFalse(r["operating_policy_changed"])

    def test_first_start_after_preparation_is_not_internal_restart(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        for t in range(10, 121, 10):
            o.feed(sample(t, relay=True))
        o.feed(sample(130, gas=True))
        self.assertEqual(o.data["active"]["start_kind"], "request_start")

    def test_gap_during_postrun_is_not_counted_as_success(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True))
        o.feed(sample(20, relay=False))
        o.feed(sample(320, relay=False))
        self.assertEqual(o.report()["observed_no_fault_scored"], 0)

    def test_off_valve_with_old_high_demand_is_not_counted_as_heating(self):
        o = Observer("test")
        s = sample(0, demand=100)
        for zone in s["zones"].values():
            zone["state"] = "off"
        o.feed(s)
        self.assertIn("pi50_count_lt1", o.current_warnings)

    def test_hot_water_mode_is_excluded_even_when_ch_relay_is_on(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True, dhw=True))
        o.feed(sample(20))
        for t in range(30, 321, 10):
            o.feed(sample(t))
        self.assertEqual(o.report()["observed_no_fault_scored"], 0)

    def test_overshoot_baseline_uses_first_post_shutdown_measurement(self):
        o = Observer("test")
        o.feed(sample(0, relay=False))
        o.feed(sample(10, gas=True, block=70))
        o.feed(sample(20, block=70, block_reported_at=BASE + 10))
        self.assertIsNone(o.data["active"]["block_at_gas_off"])
        o.feed(sample(21, block=84.4))
        o.feed(sample(30, block=102.4, code=2965))
        self.assertEqual(o.data["active"]["block_at_gas_off"], 84.4)

    def test_journal_rotates_and_model_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            j = Journal(Path(tmp), "test", max_bytes=400, backups=2)
            o = Observer("test")
            for n in range(20):
                j.write({"n": n, "data": "x" * 100}, [], o.data, o.report(), True)
            self.assertEqual(j.load(), o.data)
            logs = list(Path(tmp).glob("samples.jsonl*"))
            self.assertLessEqual(len(logs), 3)
            self.assertTrue(all(p.stat().st_size <= 400 for p in logs))

    def test_no_service_calls_or_control_domains_are_implemented(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/heating_observer"
        for p in root.glob("*.py"):
            tree = ast.parse(p.read_text())
            self.assertFalse(any(isinstance(n, ast.Attribute) and n.attr in ("async_call", "call_service", "async_register") for n in ast.walk(tree)), p)
        self.assertEqual(
            sorted(p.stem for p in root.glob("*.py")),
            ["__init__", "agents", "const", "cycle", "database", "engine", "gates",
             "ignition", "intelligence", "mechanisms", "optimization", "permissions", "replay", "safety", "sensor",
             "storage", "storage_budget", "watchdog"],
        )


class ObserverRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hass = HomeAssistant(self.tmp.name)
        setup_loader(self.hass)
        self.cfg = CONFIG_SCHEMA({DOMAIN: {}})[DOMAIN]
        self.engine = Observer(self.cfg["site_revision"])
        self.journal = Journal(Path(self.tmp.name) / "observer", self.cfg["site_revision"])
        self.runtime = Runtime(
            self.hass, self.cfg, self.engine, self.journal,
            permissions=PermissionManifest(POLICY_DATA),
            safety_invariants=INVARIANT_DATA,
        )
        self.calls = []
        self.hass.bus.async_listen("call_service", lambda event: self.calls.append(event.data))
        for key, entity in INPUTS.items():
            value = ("off" if key in ("gas", "pump", "relay", "service", "boost", "dhw", "dhw_recharging", "dhw_valve", "tapwater_active", "ww_activated") else
                     "on" if key in ("master", "policy") else "Auto" if key == "mode" else "NORMAL" if key == "flow_state_v4" else
                     "203" if key == "code" else "25")
            self.hass.states.async_set(entity, value, {"unit_of_measurement": "°C"} if key in ("block", "flow") else {})
        for zone in ZONES:
            self.hass.states.async_set(f"climate.{zone}", "heat", {"pi_heating_demand": 20, "temperature": 21, "current_temperature": 20})

    async def asyncTearDown(self):
        await self.runtime.stop()
        await self.hass.async_stop()
        self.tmp.cleanup()

    async def drain(self):
        await self.hass.async_block_till_done()
        await self.runtime.queue.join()

    async def test_disabled_startup_discards_only_explicit_observer_data(self):
        from custom_components.heating_observer import async_setup
        root = Path(self.hass.config.path("heating_observer_data"))
        root.mkdir()
        (root / "agent-platform.sqlite3").write_bytes(b"obsolete")
        recorder = Path(self.hass.config.path("home-assistant_v2.db"))
        recorder.write_bytes(b"keep")
        cfg = {DOMAIN: {"observer_enabled": False, "discard_diagnostic_data_on_start": True}}
        self.assertTrue(await async_setup(self.hass, cfg))
        self.assertFalse((root / "agent-platform.sqlite3").exists())
        self.assertEqual(recorder.read_bytes(), b"keep")
        self.assertNotIn(DOMAIN, self.hass.data)
        self.assertEqual(self.calls, [])

    async def test_homeassistant_stop_event_does_not_double_unsubscribe(self):
        await self.runtime.start()
        await self.drain()
        self.assertIsNotNone(self.runtime.stop_unsub)
        self.hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await self.hass.async_block_till_done()
        self.assertTrue(self.runtime.closing)
        self.assertIsNone(self.runtime.stop_unsub)
        self.assertTrue(self.runtime.worker.done())
        self.assertEqual(self.calls, [])

    async def test_read_only_capture_persists_incident_and_reports_learning(self):
        await self.runtime.start()
        await self.drain()
        self.hass.states.async_set(INPUTS["gas"], "on")
        await self.drain()
        self.hass.states.async_set(INPUTS["code"], "2964")
        await self.drain()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.hass.states.get(INPUTS["relay"]).state, "off")
        self.assertEqual(self.hass.states.get("climate.1p_jidelna").attributes["temperature"], 21)
        records = [json.loads(line) for line in (self.journal.root / "episodes.jsonl").read_text().splitlines()]
        self.assertTrue(any(r["kind"] == "incident_open" for r in records))
        self.assertEqual(self.engine.status, "fault_observed")

    async def test_missing_temperature_remains_unknown(self):
        self.hass.states.async_set(INPUTS["block"], "unavailable")
        await self.runtime.start()
        await self.drain()
        self.assertIn("invalid_block", self.engine.current_quality)
        self.assertIsNone(self.engine.previous["block"])
        self.assertEqual(self.calls, [])

    async def test_startup_recomputes_legacy_candidate_without_new_learning_generation(self):
        from custom_components.heating_observer.database import AgentDatabase
        db=AgentDatabase(Path(self.tmp.name)/"agent.sqlite3",self.cfg["site_revision"])
        db.initialize()
        db.write_analysis_bundle(created_at=datetime.now(UTC).timestamp()-60,
            replay={"replay_id":"legacy","generation":self.engine.data["generation"]},
            intelligence={"candidate_id":"legacy-candidate","status":"PROPOSED_FOR_HUMAN_REVIEW"})
        self.runtime.database=db
        await self.runtime.start()
        await self.drain()
        self.assertEqual(self.runtime.cached_intelligence["status"],"INSUFFICIENT_EVIDENCE")
        self.assertNotEqual(self.runtime.cached_replay["replay_id"],"legacy")
        self.assertEqual(db.latest_analysis()["intelligence"]["status"],"INSUFFICIENT_EVIDENCE")
        self.assertEqual(self.calls, [])

    async def test_ignition_snapshot_rejects_invalid_units_and_restored_values(self):
        entity = INPUTS["ion_current"]
        for raw,attrs,expected in (("54.9",{"unit_of_measurement":"µA"},54.9),
                                   ("54.9",{"unit_of_measurement":"mA"},None),
                                   ("nan",{"unit_of_measurement":"µA"},None),
                                   ("54.9",{"unit_of_measurement":"µA","restored":True},None)):
            self.hass.states.async_set(entity,raw,attrs)
            self.assertEqual(self.runtime.snapshot("test")["ion_current"],expected)
        self.assertEqual(self.calls, [])

    async def test_ion_listener_records_edges_without_duplicate_jitter_snapshots(self):
        from homeassistant.core import Event, State
        entity=INPUTS["ion_current"]
        def event(old,new):
            return Event("state_changed",{"entity_id":entity,
                "old_state":State(entity,old,{"unit_of_measurement":"µA"}),
                "new_state":State(entity,new,{"unit_of_measurement":"µA"})})
        with patch.object(self.runtime,"enqueue") as enqueue:
            self.runtime._changed(event("54.9","52.1"))
            enqueue.assert_not_called()
            for old,new in (("0","54.9"),("54.9","0"),("unavailable","54.9")):
                self.runtime._changed(event(old,new))
            self.assertEqual(enqueue.call_count,3)

    async def test_analog_coalescing_preserves_unknown_and_boiler_edges(self):
        from homeassistant.core import Event, State
        self.runtime.config["coalesce_analog"] = True
        def event(entity, old, new, unit="°C"):
            return Event("state_changed", {"entity_id": entity,
                "old_state": State(entity, old, {"unit_of_measurement": unit}),
                "new_state": State(entity, new, {"unit_of_measurement": unit})})
        with patch.object(self.runtime, "enqueue") as enqueue:
            self.runtime._changed(event(INPUTS["flow"], "45", "46"))
            enqueue.assert_not_called()
            self.runtime._changed(event(INPUTS["flow"], "46", "unavailable"))
            self.runtime._changed(event(INPUTS["code"], "200", "2964"))
            self.runtime._changed(event(INPUTS["relay"], "off", "on"))
            self.assertEqual(enqueue.call_count, 3)

    async def test_idle_retention_cannot_hide_a_start_after_fifty_seconds(self):
        baseline=self.runtime.snapshot("startup")
        baseline['ion_current']=0
        self.engine.feed(baseline)
        times=[]
        for offset in (10,20,30,40,50,60):
            item=deepcopy(baseline)
            item.update(t=baseline['t']+offset,gas=offset==60)
            reason=INPUTS['gas'] if offset==60 else 'interval'
            with patch.object(self.runtime,'snapshot',return_value=item):
                self.runtime.enqueue(reason)
            while not self.runtime.queue.empty():
                retained=self.runtime.queue.get_nowait()
                times.append(retained['t'])
                self.engine.feed(retained)
                self.runtime.queue.task_done()
        self.assertTrue(all(b-a <= self.cfg['telemetry_gap_seconds'] for a,b in zip(times,times[1:])))
        self.assertEqual(self.engine.ignition.report()['relay_off_starts'],1)
        self.assertEqual(self.calls, [])

    async def test_required_context_transitions_are_captured_read_only(self):
        await self.runtime.start()
        await self.drain()
        for key,state in (('tapwater_active','on'),('ww_activated','off'),('flow_state_v4','FAULT_COOLDOWN')):
            self.hass.states.async_set(INPUTS[key],state)
            await self.drain()
        captured=self.runtime.snapshot('check')
        self.assertTrue(captured['tapwater_active'])
        self.assertFalse(captured['ww_activated'])
        self.assertEqual(captured['flow_state_v4'],'FAULT_COOLDOWN')
        for key in ('tapwater_active','ww_activated','flow_state_v4'):
            self.assertIsNotNone(captured['reported_at'][key])
            self.assertIsNotNone(captured['changed_at'][key])
        self.assertEqual(self.engine.previous['flow_state_v4'],'FAULT_COOLDOWN')
        self.assertEqual(self.calls, [])

    async def test_live_ignition_sensor_and_checkpoint_update_without_services(self):
        self.hass.states.async_set(INPUTS["ion_current"],"0",{"unit_of_measurement":"µA"})
        await self.load_sensor_platform()
        self.hass.states.async_set(INPUTS["dhw"],"on")
        self.hass.states.async_set(INPUTS["gas"],"on")
        await self.drain()
        self.hass.states.async_set(INPUTS["ion_current"],"54.9",{"unit_of_measurement":"µA"})
        await self.drain()
        state = self.hass.states.get("sensor.heating_agent_ignition")
        self.assertEqual(state.state,"1")
        self.assertEqual(state.attributes["recent"][0]["classification"],"unexplained_relay_off")
        self.assertIn("ion_current",state.attributes["recent"][0]["signals"])
        # The runtime created by load_sensor_platform owns its own journal.
        saved=self.runtime.journal.load()
        self.assertEqual(saved["ignition_evidence"]["relay_off_starts"],1)
        self.assertFalse(state.attributes["actuator_control"])
        self.assertEqual(self.calls, [])

    async def test_climate_changes_do_not_create_pi_report_timestamps(self):
        zone = ZONES[0]
        before = self.runtime.snapshot("before")["zones"][zone]
        self.hass.states.async_set(f"climate.{zone}", "heat", {
            "pi_heating_demand": 20, "temperature": 22, "current_temperature": 20.5,
        })
        captured = self.runtime.snapshot("climate_update")
        after = captured["zones"][zone]
        self.assertEqual(before["pi"], after["pi"])
        self.assertGreater(after["climate_state_reported_at"], before["climate_state_reported_at"])
        self.assertFalse(captured["pi_report_freshness_verified"])
        self.assertEqual(after["reported_at"], after["climate_state_reported_at"])
        self.assertEqual(after["updated_at"], after["climate_state_updated_at"])
        self.assertIsNone(after["pi_reported_at"])
        self.assertIsNone(after["pi_report_age_sec"])
        self.assertEqual(after["pi_report_time_quality"], "unknown")
        self.assertEqual(self.calls, [])

    async def test_restored_climate_does_not_verify_pi_report_freshness(self):
        zone = ZONES[0]
        self.hass.states.async_set(f"climate.{zone}", "heat", {
            "pi_heating_demand": 100, "temperature": 21,
            "current_temperature": 20, "restored": True,
        })
        captured = self.runtime.snapshot("restored")
        row = captured["zones"][zone]
        self.assertIsNone(row["state"])
        self.assertFalse(captured["pi_report_freshness_verified"])
        self.assertIsNone(row["pi_reported_at"])
        self.assertIsNone(row["pi_report_age_sec"])
        self.assertEqual(row["pi_report_time_quality"], "unknown")
        self.assertEqual(self.calls, [])


    async def test_native_feedback_and_cached_pi_are_recorded_independently(self):
        zone = ZONES[0]
        self.hass.states.async_set(f"climate.{zone}", "heat", {"pi_heating_demand": 100})
        for key, value in (("heat_needed", "off"), ("zone_active", "on"), ("zone_demand", "100")):
            self.hass.states.async_set(ZONE_INPUTS[zone][key], value)
        self.hass.states.async_set(INPUTS["minimum_zone_demand"], "70")
        self.hass.states.async_set(ZONE_GROUP, "on", {"entity_id": [f"climate.{zone}"]})
        captured = self.runtime.snapshot("conflicting_cached_feedback")
        row = captured["zones"][zone]
        self.assertEqual(row["pi"], 100)
        self.assertIs(row["heat_needed"], False)
        self.assertIs(row["zone_active"], True)
        self.assertEqual(row["zone_demand"], 100)
        self.assertEqual(captured["minimum_zone_demand"], 70)
        self.assertEqual(captured["zone_policy_group"]["members"], [f"climate.{zone}"])
        self.assertFalse(row["heat_needed_report_freshness_verified"])
        self.assertEqual(row["heat_needed_source"], "cached_ha_binary_sensor_state")
        self.assertEqual(row["zone_input_reported_at"]["heat_needed"],
                         self.hass.states.get(ZONE_INPUTS[zone]["heat_needed"]).last_reported.timestamp())
        self.assertIsNone(row["pi_reported_at"])
        self.assertEqual(self.calls, [])

    async def test_unverified_native_feedback_is_null_and_never_inferred_from_pi(self):
        zone = ZONES[0]
        entity = ZONE_INPUTS[zone]["heat_needed"]
        self.hass.states.async_set(f"climate.{zone}", "heat", {"pi_heating_demand": 100})
        self.assertIsNone(self.runtime.snapshot("missing")["zones"][zone]["heat_needed"])
        for value, attrs in (("unknown", {}), ("unavailable", {}), ("invalid", {}),
                             ("on", {"restored": True})):
            with self.subTest(value=value, attrs=attrs):
                self.hass.states.async_set(entity, value, attrs)
                row = self.runtime.snapshot("invalid_native")["zones"][zone]
                self.assertIsNone(row["heat_needed"])
                self.assertFalse(row["heat_needed_report_freshness_verified"])
                self.assertEqual(row["pi"], 100)
        self.hass.states.async_set(entity, "on")
        self.assertIs(self.runtime.snapshot("on")["zones"][zone]["heat_needed"], True)
        self.assertEqual(self.calls, [])

    async def test_invalid_zone_policy_inputs_remain_serializable_unknowns(self):
        zone = ZONES[0]
        for value in ("nan", "inf", "-inf", "unavailable"):
            with self.subTest(value=value):
                self.hass.states.async_set(ZONE_INPUTS[zone]["zone_demand"], value)
                self.hass.states.async_set(INPUTS["minimum_zone_demand"], value)
                self.hass.states.async_set(ZONE_INPUTS[zone]["zone_active"], "unknown")
                captured = self.runtime.snapshot("invalid_policy")
                self.assertIsNone(captured["zones"][zone]["zone_demand"])
                self.assertIsNone(captured["zones"][zone]["zone_active"])
                self.assertIsNone(captured["minimum_zone_demand"])
                json.dumps(captured, allow_nan=False)
        self.assertIsNone(self.runtime.snapshot("missing_group")["zone_policy_group"]["members"])
        for value, attrs in (("on", {"restored": True, "entity_id": ["climate.fake"]}),
                             ("unavailable", {"entity_id": ["climate.fake"]}),
                             ("on", {"entity_id": "climate.fake"})):
            self.hass.states.async_set(ZONE_GROUP, value, attrs)
            self.assertIsNone(self.runtime.snapshot("invalid_group")["zone_policy_group"]["members"])

    async def test_native_on_off_edges_are_journaled_during_idle_throttle(self):
        zone = ZONES[0]
        entity = ZONE_INPUTS[zone]["heat_needed"]
        self.hass.states.async_set(entity, "off")
        await self.runtime.start()
        await self.drain()
        self.runtime.enqueue("interval")
        await self.drain()
        idle_time = self.runtime.last_idle_at
        for value in ("on", "off"):
            self.hass.states.async_set(entity, value)
            await self.drain()
        rows = [json.loads(line) for line in (self.journal.root / "samples.jsonl").read_text().splitlines()]
        edges = [r for r in rows if r["reason"] == entity]
        self.assertEqual([r["zones"][zone]["heat_needed"] for r in edges], [True, False])
        self.assertEqual(self.runtime.last_idle_at, idle_time)
        self.assertEqual(self.runtime.dropped, 0)
        self.assertEqual(self.calls, [])

    async def test_group_attribute_change_is_captured_without_state_transition(self):
        members = [f"climate.{ZONES[0]}"]
        self.hass.states.async_set(ZONE_GROUP, "on", {"entity_id": members})
        await self.runtime.start()
        await self.drain()
        members = members + ["climate.unsupported_zone"]
        self.hass.states.async_set(ZONE_GROUP, "on", {"entity_id": members})
        await self.drain()
        rows = [json.loads(line) for line in (self.journal.root / "samples.jsonl").read_text().splitlines()]
        edge = [r for r in rows if r["reason"] == ZONE_GROUP][-1]
        self.assertEqual(edge["zone_policy_group"]["state"], "on")
        self.assertEqual(edge["zone_policy_group"]["members"], members)
        self.assertEqual(self.calls, [])

    async def test_threshold_changes_are_persisted_by_the_existing_listener(self):
        await self.runtime.start()
        await self.drain()
        for key, value in (("minimum_zone_demand", "75"), ("minimum_zones", "3"),
                           ("minimum_demand", "40")):
            self.hass.states.async_set(INPUTS[key], value)
            await self.drain()
        rows = [json.loads(line) for line in (self.journal.root / "samples.jsonl").read_text().splitlines()]
        for key, value in (("minimum_zone_demand", 75), ("minimum_zones", 3), ("minimum_demand", 40)):
            edge = [r for r in rows if r["reason"] == INPUTS[key]][-1]
            self.assertEqual(edge[key], value)
        self.assertEqual(self.calls, [])

    async def test_zone_climate_attribute_changes_do_not_upgrade_feedback_freshness(self):
        zone = ZONES[0]
        self.hass.states.async_set(ZONE_INPUTS[zone]["heat_needed"], "on")
        before = self.runtime.snapshot("before")["zones"][zone]
        await self.runtime.start()
        await self.drain()
        self.hass.states.async_set(f"climate.{zone}", "heat", {"pi_heating_demand": 25, "temperature": 22})
        await self.drain()
        rows = [json.loads(line) for line in (self.journal.root / "samples.jsonl").read_text().splitlines()]
        after = [r["zones"][zone] for r in rows if r["reason"] == f"climate.{zone}"][-1]
        self.assertEqual(after["pi"], 25)
        self.assertEqual(after["zone_input_reported_at"]["heat_needed"],
                         before["zone_input_reported_at"]["heat_needed"])
        self.assertFalse(after["heat_needed_report_freshness_verified"])
        self.assertIsNone(after["pi_reported_at"])
        self.assertEqual(self.calls, [])

    async def test_one_existing_listener_covers_all_zone_and_policy_inputs(self):
        self.assertEqual(len(CRITICAL), len(set(CRITICAL)))
        self.assertIn(ZONE_GROUP, CRITICAL)
        for zone in ZONES:
            self.assertIn(f"climate.{zone}", CRITICAL)
            for entity in ZONE_INPUTS[zone].values():
                self.assertIn(entity, CRITICAL)
        for key in ("policy", "active_zones", "average_demand", "minimum_zone_demand",
                    "minimum_zones", "minimum_demand"):
            self.assertIn(INPUTS[key], CRITICAL)
        await self.runtime.start()
        await self.drain()
        self.assertEqual(len(self.runtime.unsubs), 2)
        self.assertEqual(self.calls, [])

    async def test_storage_failure_is_visible_and_heating_is_untouched(self):
        with patch.object(self.journal, "write", side_effect=OSError("simulated disk full")):
            await self.runtime.start()
            await self.drain()
        self.assertEqual(self.runtime.storage_error, "OSError")
        self.assertEqual(self.calls, [])
        self.runtime.enqueue("recovery")
        await self.drain()
        self.assertIsNone(self.runtime.storage_error)
        self.assertIn("capture_gap", self.engine.current_quality)

    async def test_queue_overflow_is_visible_not_silent(self):
        for _ in range(260):
            self.runtime.enqueue("burst")
        self.assertEqual(self.runtime.dropped, 4)
        self.assertTrue(self.runtime.capture_gap)
        # Drain without creating a worker for this isolated queue-bound test.
        while not self.runtime.queue.empty():
            self.runtime.queue.get_nowait()
            self.runtime.queue.task_done()

    async def load_sensor_platform(self):
        source = Path(__file__).resolve().parents[1] / "custom_components/heating_observer"
        target = Path(self.tmp.name) / "custom_components/heating_observer"
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__"))
        self.hass.config_entries = ConfigEntries(self.hass, {})
        device_registry.async_setup(self.hass)
        await device_registry.async_load(self.hass, load_empty=True)
        await entity_registry.async_load(self.hass, load_empty=True)
        self.assertTrue(await async_setup_component(self.hass, DOMAIN, {DOMAIN: self.cfg}))
        self.runtime = self.hass.data[DOMAIN]
        await self.drain()

    async def test_large_opportunity_details_preserve_recorder_summary_and_live_data(self):
        from homeassistant.components.recorder.db_schema import (
            MAX_STATE_ATTRS_BYTES, StateAttributes,
        )
        from homeassistant.const import EVENT_STATE_CHANGED
        from homeassistant.core import Event, State
        from homeassistant.helpers.dispatcher import async_dispatcher_send
        from custom_components.heating_observer.const import SIGNAL

        await self.load_sensor_platform()
        items = [
            {"opportunity_id": f"synthetic-{i}", "status": "NEW",
             "evidence": {"note": "Měření " * 500}}
            for i in range(20)
        ]
        summary = {"count": 20, "by_status": {"NEW": 20},
                   "by_category": {"synthetic": 20}, "items": items,
                   "auto_pr_eligible": 0, "shadow_validate": 0}
        self.runtime.cached_opportunities = deepcopy(summary)
        async_dispatcher_send(self.hass, SIGNAL)
        await self.hass.async_block_till_done()
        state = self.hass.states.get("sensor.heating_agent_opportunities")
        self.assertEqual(state.state, "20")
        self.assertEqual(state.attributes["items"], items)
        self.assertGreater(
            len(json.dumps(dict(state.attributes), ensure_ascii=False).encode()),
            MAX_STATE_ATTRS_BYTES,
        )
        event_data = {"entity_id": state.entity_id, "old_state": None,
                      "new_state": state}
        recorded = StateAttributes.shared_attrs_bytes_from_event(
            Event(EVENT_STATE_CHANGED, event_data), None,
        )
        self.assertLess(len(recorded), MAX_STATE_ATTRS_BYTES)
        attributes = json.loads(recorded)
        self.assertEqual(attributes["count"], 20)
        self.assertEqual(attributes["by_status"], {"NEW": 20})
        self.assertEqual(attributes["by_category"], {"synthetic": 20})
        self.assertEqual(attributes["auto_pr_eligible"], 0)
        self.assertEqual(attributes["shadow_validate"], 0)
        self.assertEqual(attributes["autonomy_policy"]["red"], "HUMAN_SAFETY_REVIEW")
        self.assertFalse(attributes["actuator_control"])
        self.assertNotIn("items", attributes)
        self.assertEqual(self.runtime.cached_opportunities, summary)

        # Reproduce the original loss through Core's actual size guard,
        # using the same attributes without integration exclusion metadata.
        legacy = State(state.entity_id, state.state, dict(state.attributes))
        with self.assertLogs("homeassistant.components.recorder.db_schema", level="WARNING"):
            dropped = StateAttributes.shared_attrs_bytes_from_event(
                Event(EVENT_STATE_CHANGED, {**event_data, "new_state": legacy}), None,
            )
        self.assertEqual(dropped, b"{}")
        self.assertEqual(self.calls, [])

    async def test_recorder_keeps_thermal_warnings_quality_and_other_agent_details(self):
        from homeassistant.components.recorder.db_schema import StateAttributes
        from homeassistant.const import EVENT_STATE_CHANGED
        from homeassistant.core import Event
        from homeassistant.helpers.dispatcher import async_dispatcher_send
        from custom_components.heating_observer.const import SIGNAL

        await self.load_sensor_platform()
        self.runtime.engine.current_warnings = ["block_above_75"]
        self.runtime.engine.current_quality = ["stale_block"]
        self.runtime.storage_error = "OSError"
        self.runtime.cached_watchdog = {
            "status": "UNHEALTHY", "problems": ["storage"],
            "items": [{"diagnostic": "other-agent-detail"}],
        }
        async_dispatcher_send(self.hass, SIGNAL)
        await self.hass.async_block_till_done()

        def recorded_attributes(entity_id):
            state = self.hass.states.get(entity_id)
            return json.loads(StateAttributes.shared_attrs_bytes_from_event(
                Event(EVENT_STATE_CHANGED, {
                    "entity_id": entity_id, "old_state": None, "new_state": state,
                }), None,
            ))

        status = self.hass.states.get("sensor.heating_observer_status")
        self.assertEqual(status.state, "Chyba ukládání")
        attributes = recorded_attributes(status.entity_id)
        self.assertEqual(attributes["warning_hypotheses"], ["block_above_75"])
        self.assertTrue(attributes["warning_descriptions"])
        self.assertEqual(attributes["data_quality"], ["stale_block"])
        self.assertEqual(attributes["storage_error"], "OSError")
        self.assertFalse(attributes["actuator_control"])
        watchdog = recorded_attributes("sensor.heating_agent_watchdog")
        self.assertEqual(watchdog["problems"], ["storage"])
        self.assertEqual(watchdog["items"], [{"diagnostic": "other-agent-detail"}])
        self.assertFalse(watchdog["actuator_control"])
        self.assertEqual(self.calls, [])

    async def test_real_ha_loader_creates_read_only_agent_diagnostic_sensors(self):
        await self.load_sensor_platform()
        expected = {
            "sensor.heating_observer_status": "shadow_only",
            "sensor.heating_observer_learning": "shadow_only",
            "sensor.heating_agent_platform": "read_only",
            "sensor.heating_agent_diagnostic": None,
            "sensor.heating_agent_knowledge": None,
            "sensor.heating_agent_baseline": None,
            "sensor.heating_agent_replay": None,
            "sensor.heating_agent_intelligence": None,
            "sensor.heating_agent_safety": None,
            "sensor.heating_agent_permissions": None,
            "sensor.heating_agent_watchdog": None,
            "sensor.heating_agent_release_gate": None,
            "sensor.heating_agent_opportunities": None,
            "sensor.heating_agent_efficiency": None,
        }
        for entity_id, mode in expected.items():
            entity = self.hass.states.get(entity_id)
            self.assertIsNotNone(entity, entity_id)
            self.assertNotEqual(entity.state, "unavailable")
            if mode is not None:
                self.assertEqual(entity.attributes["mode"], mode)
            self.assertFalse(entity.attributes.get("actuator_control", False))
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

