"""Passive local recorder and agent observation fabric. No actuator services."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
from datetime import timedelta
from functools import partial
import logging
import sqlite3
from pathlib import Path

import voluptuous as vol

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, discovery
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.util import dt as dt_util

from .agents import DiagnosticAgent, KnowledgeAgent
from .const import CRITICAL, DOMAIN, INPUTS, SIGNAL, VERSION, ZONE_GROUP, ZONE_INPUTS, ZONES
from .cycle import RequestCycleBuilder
from .database import AgentDatabase
from .engine import Observer, number
from .gates import CodeAgentPlanner, DeploymentPlanner, ReleaseGate
from .intelligence import HeatingIntelligenceAgent
from .permissions import PermissionManifest
from .optimization import (
    ComfortAgent,
    DataQualityAgent,
    EnergyEfficiencyAgent,
    HydraulicsOptimizationAgent,
    MaintenanceAgent,
    OpportunityOrchestrator,
    ScheduleOptimizationAgent,
)
from .replay import ReplayValidationAgent
from .safety import SafetySentinel
from .storage import Journal, discard_observer_data
from .storage_budget import DiagnosticBudgetExceeded
from .watchdog import AgentWatchdog

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = vol.Schema({
    vol.Optional(DOMAIN): vol.Schema({
        vol.Optional("site_revision", default="hydraulika-20260921-neoverena"): vol.All(cv.string, vol.Match(r"^[a-zA-Z0-9_-]{1,64}$")),
        vol.Optional("sample_seconds", default=10): vol.All(vol.Coerce(int), vol.Range(min=5, max=30)),
        vol.Optional("telemetry_gap_seconds", default=45): vol.All(vol.Coerce(int), vol.Range(min=30, max=300)),
        vol.Optional("comparison_lead_seconds", default=60): vol.All(vol.Coerce(int), vol.Range(min=10, max=180)),
        vol.Optional("observer_enabled", default=True): cv.boolean,
        vol.Optional("discard_diagnostic_data_on_start", default=False): cv.boolean,
        vol.Optional("bounded_database", default=True): cv.boolean,
        vol.Optional("archive_directory", default=""): cv.string,
        vol.Optional("coalesce_analog", default=False): cv.boolean,
        vol.Optional("publish_seconds", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=60)),
        vol.Optional("cache_seconds", default=60): vol.All(vol.Coerce(int), vol.Range(min=60, max=900)),
        vol.Optional("journal_mb", default=16): vol.All(vol.Coerce(int), vol.Range(min=2, max=64)),
    }),
}, extra=vol.ALLOW_EXTRA)


class Runtime:
    def __init__(
        self,
        hass: HomeAssistant,
        config: dict,
        engine: Observer,
        journal: Journal,
        permissions: PermissionManifest,
        safety_invariants: dict,
        database: AgentDatabase | None = None,
    ):
        self.hass, self.config, self.engine, self.journal = hass, config, engine, journal
        self.database = database
        self.request_cycles = RequestCycleBuilder(
            config["site_revision"], telemetry_gap=config["telemetry_gap_seconds"]
        )
        self.diagnostic_agent = DiagnosticAgent()
        self.knowledge_agent = KnowledgeAgent()
        self.permissions = permissions
        self.permission_audit = self.permissions.audit()
        self.replay_agent = ReplayValidationAgent(self.permissions)
        self.intelligence_agent = HeatingIntelligenceAgent(self.permissions)
        self.safety_sentinel = SafetySentinel(self.permissions, safety_invariants)
        self.watchdog_agent = AgentWatchdog(self.permissions)
        self.code_agent = CodeAgentPlanner(self.permissions)
        self.release_gate_agent = ReleaseGate(self.permissions)
        self.deployment_agent = DeploymentPlanner(self.permissions)
        self.opportunity_orchestrator = OpportunityOrchestrator(self.permissions)
        self.energy_agent = EnergyEfficiencyAgent(self.permissions)
        self.comfort_agent = ComfortAgent(self.permissions)
        self.schedule_agent = ScheduleOptimizationAgent(self.permissions)
        self.hydraulics_agent = HydraulicsOptimizationAgent(self.permissions)
        self.maintenance_agent = MaintenanceAgent(self.permissions)
        self.data_quality_agent = DataQualityAgent(self.permissions)
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self.worker = None
        self.unsubs = []
        self.stop_unsub = None
        self.closing = False
        self.capture_gap = False
        self.dropped = 0
        self.storage_error = None
        self.agent_storage_error = None if database is not None else "DatabaseUnavailable"
        self.last_saved_at = 0.0
        self.last_idle_at = 0.0
        self.last_captured_at = None
        self.last_written_at = None
        self.last_agent_written_at = None
        self.cached_report = engine.report()
        self.cached_agent_stats = {
            "backend": "unavailable",
            "events": 0,
            "samples": 0,
            "cycles": 0,
            "baseline_cycles": 0,
            "incidents": 0,
            "diagnostics": 0,
            "knowledge_entries": 0,
        }
        self.cached_baseline = {
            "cycles": 0,
            "max_rise_mean_c_per_min": None,
            "average_requesting_zones_mean": None,
            "meaning": "observed baseline only; not an operating or safety limit",
        }
        self.last_diagnostic = None
        self.cached_knowledge = {
            "entries": 0,
            "by_kind": {},
            "latest": [],
            "facts_promoted_from_hypotheses": 0,
        }
        self.cached_incidents = []
        self.cached_replay = None
        self.cached_intelligence = None
        self.cached_safety = {
            "agent": "safety-sentinel-v1",
            "status": "UNKNOWN",
            "violations": [],
            "warnings": [],
            "actuator_control": False,
        }
        self.cached_watchdog = {
            "agent": "watchdog-v1",
            "status": "DEGRADED",
            "problems": ["awaiting first evaluation"],
            "actuator_control": False,
            "service_call_api": False,
        }
        self.cached_code_plan = self.code_agent.plan([])
        self.cached_release_gate = self.release_gate_agent.evaluate(
            code_plan=self.cached_code_plan,
            ci_green=None,
            safety_status="UNKNOWN",
            replay=None,
        )
        self.cached_deployment_plan = self.deployment_agent.plan()
        self.last_replay_generation = -1
        self.last_safety_status = None
        self.permission_audit_persisted = False
        self.last_optimization_at = 0.0
        self.last_cache_at = 0.0
        self.last_publish_at = 0.0
        self.cached_optimization = {
            "window_seconds": 86400,
            "samples": 0,
            "gas_meter_available": False,
            "zones": {},
        }
        self.cached_opportunities = {
            "count": 0,
            "by_status": {},
            "by_category": {},
            "items": [],
            "auto_pr_eligible": 0,
            "shadow_validate": 0,
        }

    def _read(self, entity_id):
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable") or state.attributes.get("restored"):
            return None, state
        return state.state, state

    @callback
    def snapshot(self, reason: str) -> dict:
        now = dt_util.utcnow().timestamp()
        sample = {"t": now, "schema": 1, "version": VERSION, "reason": reason,
                  "revision": self.config["site_revision"], "ages": {}, "zones": {},
                  "reported_at": {}, "changed_at": {}, "gap": self.capture_gap,
                  "pi_report_freshness_verified": False}
        self.capture_gap = False
        for key, entity_id in INPUTS.items():
            raw, state = self._read(entity_id)
            if key in ("gas", "pump", "relay", "master", "service", "policy", "boost", "dhw", "dhw_recharging", "dhw_valve", "tapwater_active", "ww_activated"):
                value = True if raw == "on" else False if raw == "off" else None
            elif key in ("mode", "flow_state_v4"):
                value = raw
            else:
                value = number(raw)
            sample[key] = value
            if key == "ion_current" and state and state.attributes.get("unit_of_measurement") not in ("µA", "μA", "uA"):
                sample[key] = None
            reported = state.last_reported.timestamp() if state else None
            sample["reported_at"][key] = reported
            sample["changed_at"][key] = state.last_changed.timestamp() if state else None
            if key in ("block", "flow"):
                sample["ages"][key] = now - reported if raw is not None and reported else None
                if state and state.attributes.get("unit_of_measurement") not in ("°C", "C"):
                    sample[key] = None
            if key == "block":
                sample["block_reported_at"] = reported
        windows = self.hass.states.get("sensor.heating_schedule_windows")
        active_helpers = windows.attributes.get("active_helpers", []) if windows and windows.state == "ready" else None
        sample["schedule_active_count"] = len(active_helpers) if active_helpers is not None else None

        weather = self.hass.states.get("weather.forecast_domov")
        sample["outside_temperature"] = (
            number(weather.attributes.get("temperature")) if weather is not None else None
        )
        sample["outside_humidity"] = (
            number(weather.attributes.get("humidity")) if weather is not None else None
        )
        family = self.hass.states.get("person.rodina")
        sample["family_home"] = (
            True if family and family.state == "home"
            else False if family and family.state == "not_home"
            else None
        )
        gas_price_raw, _ = self._read("input_number.heating_gas_price_czk_kwh")
        sample["gas_price_czk_kwh"] = number(gas_price_raw)

        group_raw, group_state = self._read(ZONE_GROUP)
        members = group_state.attributes.get("entity_id") if group_raw is not None else None
        sample["zone_policy_group"] = {
            "state": group_raw,
            "members": list(members) if isinstance(members, (list, tuple)) else None,
            "state_reported_at": group_state.last_reported.timestamp() if group_state else None,
            "state_updated_at": group_state.last_updated.timestamp() if group_state else None,
        }

        for zone in ZONES:
            raw, state = self._read(f"climate.{zone}")
            attrs = state.attributes if state else {}
            row = {"state": raw, "pi": number(attrs.get("pi_heating_demand")),
                   "target": number(attrs.get("temperature")),
                   "room": number(attrs.get("current_temperature")),
                   "action": attrs.get("hvac_action"),
                   "reported_at": state.last_reported.timestamp() if state else None,
                   "updated_at": state.last_updated.timestamp() if state else None,
                   "climate_state_reported_at": state.last_reported.timestamp() if state else None,
                   "climate_state_updated_at": state.last_updated.timestamp() if state else None,
                   "pi_source": "cached_ha_climate_attribute",
                   "pi_reported_at": None,
                   "pi_report_age_sec": None,
                   "pi_report_time_quality": "unknown",
                   "in_window": f"input_boolean.{zone}_schedule_active" in active_helpers if active_helpers is not None else None}
            row["zone_input_reported_at"] = {}
            row["zone_input_updated_at"] = {}
            for key, entity_id in ZONE_INPUTS[zone].items():
                input_raw, input_state = self._read(entity_id)
                row[key] = (
                    number(input_raw) if key == "zone_demand"
                    else True if input_raw == "on" else False if input_raw == "off" else None
                )
                row["zone_input_reported_at"][key] = input_state.last_reported.timestamp() if input_state else None
                row["zone_input_updated_at"][key] = input_state.last_updated.timestamp() if input_state else None
            # These are HA cache receipt times, not verified device report times.
            row["heat_needed_source"] = "cached_ha_binary_sensor_state"
            row["heat_needed_report_freshness_verified"] = False
            for key, entity_id in {
                "comfort": f"input_number.{zone}_last_comfort",
                "calendar": f"input_boolean.schedule_enable_{zone}",
                "manual": f"input_boolean.{zone}_manual_override",
                "manual_type": f"input_select.{zone}_manual_override_type",
                "timer": f"timer.{zone}_manual_override",
            }.items():
                row[key] = self._read(entity_id)[0]
            sample["zones"][zone] = row
        return sample

    @callback
    def enqueue(self, reason="interval"):
        if self.closing:
            return
        sample = self.snapshot(reason)
        if reason == "interval" and not (sample.get("gas") or sample.get("relay") or sample.get("pump") or self.engine.data["active"]):
            # Retained idle observations must stay inside the diagnostic
            # continuity budget: a 60s throttle would hide edges with a 45s gap.
            idle_seconds = min(30, self.config["telemetry_gap_seconds"] / 2)
            if sample["t"] - self.last_idle_at < idle_seconds:
                self.capture_gap |= sample["gap"]
                return
            self.last_idle_at = sample["t"]
        try:
            self.queue.put_nowait(sample)
            self.last_captured_at = sample["t"]
        except asyncio.QueueFull:
            self.dropped += 1
            self.capture_gap = True

    @callback
    def _changed(self, event):
        if event.data["entity_id"] == INPUTS["ion_current"]:
            old, new = event.data.get("old_state"), event.data.get("new_state")
            # Capture edges and availability/unit changes immediately, while
            # ordinary positive-current jitter uses existing periodic samples.
            # Do not duplicate full zone snapshots at every ion-current tick.
            if old is not None and new is not None:
                before, after = number(old.state), number(new.state)
                if (before is not None and after is not None and before > 0 and after > 0
                        and all(s.attributes.get("unit_of_measurement") in ("µA", "μA", "uA")
                                and not s.attributes.get("restored") for s in (old, new))):
                    return
        entity = event.data["entity_id"]
        # Routine analog jitter uses the periodic sample; keep unknown,
        # restored/unit changes and every discrete demand/fault/actuator edge.
        if self.config.get("coalesce_analog") and entity in {
            INPUTS[k] for k in ("block", "flow", "average_demand")
        }:
            old, new = event.data.get("old_state"), event.data.get("new_state")
            if (old is not None and new is not None
                    and number(old.state) is not None and number(new.state) is not None
                    and old.attributes.get("unit_of_measurement") == new.attributes.get("unit_of_measurement")
                    and not old.attributes.get("restored") and not new.attributes.get("restored")):
                return
        self.enqueue(entity)

    @callback
    def _interval(self, now):
        self.enqueue()

    async def _refresh_agent_cache(self):
        if self.database is None:
            return
        self.cached_agent_stats = await self.hass.async_add_executor_job(self.database.stats)
        self.cached_baseline = await self.hass.async_add_executor_job(self.database.baseline_summary)
        self.last_diagnostic = await self.hass.async_add_executor_job(self.database.latest_diagnostic)
        self.cached_knowledge = await self.hass.async_add_executor_job(self.database.knowledge_summary)
        self.cached_incidents = await self.hass.async_add_executor_job(self.database.recent_incidents, 5)
        analysis = await self.hass.async_add_executor_job(self.database.latest_analysis)
        if analysis.get("replay"):
            self.cached_replay = analysis["replay"]
            self.last_replay_generation = int(self.cached_replay.get("generation", -1))
        if analysis.get("intelligence"):
            self.cached_intelligence = analysis["intelligence"]
        if analysis.get("safety"):
            self.cached_safety = analysis["safety"]
            self.last_safety_status = self.cached_safety.get("status")
        if analysis.get("release_gate"):
            self.cached_release_gate = analysis["release_gate"]
        if analysis.get("watchdog"):
            self.cached_watchdog = analysis["watchdog"]
        self.cached_optimization = await self.hass.async_add_executor_job(
            self.database.optimization_summary
        )
        self.cached_opportunities = await self.hass.async_add_executor_job(
            self.database.opportunity_summary
        )

    async def start(self):
        if self.database is not None:
            try:
                await self._refresh_agent_cache()
                self.agent_storage_error = None
            except Exception as error:
                self.agent_storage_error = type(error).__name__
                _LOGGER.exception("Heating agent database cache cannot be loaded")
        # Re-evaluate retained episodes with the installed review policy. A
        # cached candidate from an older release must not survive unchanged
        # merely because the learning generation has not advanced yet.
        self.last_replay_generation = -1
        self.worker = self.hass.async_create_background_task(self._consume(), DOMAIN)
        self.unsubs.append(async_track_state_change_event(self.hass, CRITICAL, self._changed))
        self.unsubs.append(async_track_time_interval(self.hass, self._interval, timedelta(seconds=self.config["sample_seconds"])))
        self.stop_unsub = self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, self.stop)
        self.enqueue("startup")

    async def _consume(self):
        while True:
            sample = await self.queue.get()
            events = []
            cycles = []
            diagnostics = []
            knowledge_entries = []
            safety_changed = False
            try:
                if sample is None:
                    return

                cycles = self.request_cycles.feed(sample)
                cycle_context = self.request_cycles.active_cycle_id
                if cycle_context is None:
                    completed = [x for x in cycles if x["kind"] == "cycle_completed"]
                    if completed:
                        cycle_context = completed[-1]["cycle"]["cycle_id"]

                events = self.engine.feed(sample)
                for event in events:
                    if event.get("kind") == "incident_open":
                        event["request_cycle_id"] = cycle_context
                        diagnostic = self.diagnostic_agent.analyze(event)
                        diagnostics.append(diagnostic)
                        knowledge_entries.extend(
                            self.knowledge_agent.entries_for(diagnostic, created_at=float(event["t"]))
                        )

                checkpoint = bool(events or cycles or diagnostics) or sample["t"] - self.last_saved_at >= 60
                if checkpoint:
                    self.cached_report = self.engine.report()

                replay_result = None
                intelligence_result = None
                if self.engine.data["generation"] != self.last_replay_generation:
                    replay_result = await self.hass.async_add_executor_job(
                        partial(self.replay_agent.run,
                            deepcopy(self.engine.data["episodes"]),
                            revision=self.engine.revision,
                            generation=self.engine.data["generation"],
                            lead_budget=self.config["comparison_lead_seconds"]),
                    )
                    intelligence_result = self.intelligence_agent.propose(replay_result)
                    self.cached_replay = replay_result
                    self.cached_intelligence = intelligence_result
                    self.last_replay_generation = self.engine.data["generation"]

                event_log_append_only = False
                if self.database is not None:
                    try:
                        event_log_append_only = await self.hass.async_add_executor_job(
                            self.database.event_log_is_append_only
                        )
                    except Exception:
                        event_log_append_only = False

                safety_result = self.safety_sentinel.evaluate(
                    sample,
                    runtime={
                        "actuator_control": False,
                        "service_call_api": False,
                        "agent_storage_error": self.agent_storage_error,
                        "event_log_append_only": event_log_append_only,
                    },
                    permission_audit=self.permission_audit,
                    knowledge_summary=self.cached_knowledge,
                    intelligence_candidate=self.cached_intelligence,
                )
                safety_changed = safety_result.get("status") != self.last_safety_status
                self.cached_safety = safety_result
                self.last_safety_status = safety_result.get("status")

                self.cached_release_gate = self.release_gate_agent.evaluate(
                    code_plan=self.cached_code_plan,
                    ci_green=None,
                    safety_status=self.cached_safety.get("status", "UNKNOWN"),
                    replay=self.cached_replay,
                )
                self.cached_watchdog = self.watchdog_agent.evaluate(
                    observer_storage_error=self.storage_error,
                    agent_storage_error=self.agent_storage_error,
                    permission_audit=self.permission_audit,
                    safety=self.cached_safety,
                    knowledge_summary=self.cached_knowledge,
                    last_agent_written_at=self.last_agent_written_at,
                    now=float(sample["t"]),
                )

                try:
                    await self.hass.async_add_executor_job(
                        self.journal.write, sample, events, deepcopy(self.engine.data),
                        deepcopy(self.cached_report), checkpoint,
                    )
                    self.last_written_at = sample["t"]
                    if checkpoint:
                        self.last_saved_at = sample["t"]
                    self.storage_error = None
                except Exception as error:
                    self.storage_error = type(error).__name__
                    self.capture_gap = True
                    if self.engine.data["active"]:
                        self.engine.data["active"]["bad_before_fault"] = True
                    if events:
                        for episode in self.engine.data["episodes"]:
                            if any(e.get("id") == episode["id"] for e in events):
                                episode["eligible"] = False
                                episode["outcome"] = "censored_storage"
                        self.cached_report = self.engine.report()
                    _LOGGER.exception("Heating observer could not record an observation")

                if self.database is not None:
                    try:
                        rotated = await self.hass.async_add_executor_job(self.database.prepare_batch)
                        if rotated:
                            self.last_cache_at = 0.0
                            self.last_optimization_at = 0.0
                            self.permission_audit_persisted = False
                        await self.hass.async_add_executor_job(
                            self.database.write_batch,
                            sample, cycles, events, diagnostics, knowledge_entries,
                        )
                        self.last_agent_written_at = sample["t"]
                        self.agent_storage_error = None

                        if float(sample["t"]) - self.last_optimization_at >= 900:
                            optimization_summary = await self.hass.async_add_executor_job(
                                self.database.optimization_summary
                            )
                            opportunities = []
                            opportunities.extend(self.energy_agent.evaluate(optimization_summary))
                            opportunities.extend(self.comfort_agent.evaluate(optimization_summary))
                            opportunities.extend(self.schedule_agent.evaluate(optimization_summary))
                            opportunities.extend(
                                self.hydraulics_agent.evaluate(optimization_summary, self.cached_replay)
                            )
                            opportunities.extend(
                                self.maintenance_agent.evaluate(optimization_summary, self.cached_safety)
                            )
                            opportunities.extend(
                                self.data_quality_agent.evaluate(optimization_summary, sample)
                            )
                            opportunities = self.opportunity_orchestrator.consolidate(opportunities)
                            await self.hass.async_add_executor_job(
                                partial(
                                    self.database.upsert_opportunities,
                                    opportunities,
                                    observed_at=float(sample["t"]),
                                )
                            )
                            self.cached_optimization = optimization_summary
                            self.cached_opportunities = await self.hass.async_add_executor_job(
                                self.database.opportunity_summary
                            )
                            self.last_optimization_at = float(sample["t"])

                        persist_analysis = (
                            replay_result is not None
                            or intelligence_result is not None
                            or safety_changed
                            or checkpoint
                            or not self.permission_audit_persisted
                        )
                        if persist_analysis:
                            await self.hass.async_add_executor_job(
                                partial(
                                    self.database.write_analysis_bundle,
                                    created_at=float(sample["t"]),
                                    replay=replay_result,
                                    intelligence=intelligence_result,
                                    safety=self.cached_safety if (safety_changed or checkpoint) else None,
                                    permission_audit=self.permission_audit if not self.permission_audit_persisted else None,
                                    release_gate=self.cached_release_gate if checkpoint else None,
                                    watchdog=self.cached_watchdog if checkpoint else None,
                                )
                            )
                            self.permission_audit_persisted = True
                        if rotated or diagnostics or float(sample["t"]) - self.last_cache_at >= self.config["cache_seconds"]:
                            await self._refresh_agent_cache()
                            self.last_cache_at = float(sample["t"])
                    except DiagnosticBudgetExceeded as error:
                        self.agent_storage_error = type(error).__name__
                        self.database = None
                        self.cached_agent_stats = {"backend": "unavailable", "reason": str(error)}
                        _LOGGER.warning("Heating agent SQLite paused: %s", error)
                    except Exception as error:
                        self.agent_storage_error = type(error).__name__
                        if isinstance(error, sqlite3.Error) and getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL:
                            self.database = None
                            self.cached_agent_stats = {"backend": "unavailable", "reason": "SQLite capacity reached"}
                            _LOGGER.warning("Heating agent SQLite paused after SQLITE_FULL")
                        else:
                            _LOGGER.exception("Heating agent database could not record an observation")
            except Exception as error:
                self.storage_error = self.storage_error or type(error).__name__
                self.capture_gap = True
                _LOGGER.exception("Heating observer processing failed")
            finally:
                self.queue.task_done()
                now = dt_util.utcnow().timestamp()
                if events or cycles or diagnostics or safety_changed or now - self.last_publish_at >= self.config["publish_seconds"]:
                    self.last_publish_at = now
                    async_dispatcher_send(self.hass, SIGNAL)

    async def stop(self, event=None):
        if self.closing:
            return
        self.closing = True
        for unsub in self.unsubs:
            unsub()
        self.unsubs.clear()
        # async_listen_once removes itself before invoking this callback.
        # Only unsubscribe it manually when stop() was called outside the HA stop event.
        if event is None and self.stop_unsub is not None:
            self.stop_unsub()
        self.stop_unsub = None
        await self.queue.join()
        events = self.engine.stop()
        try:
            await self.hass.async_add_executor_job(
                self.journal.write, None, events, deepcopy(self.engine.data), self.engine.report(), True,
            )
        except Exception:
            _LOGGER.exception("Heating observer checkpoint at shutdown failed")
        if self.database is not None:
            try:
                await self.hass.async_add_executor_job(self.database.prepare_batch)
                await self.hass.async_add_executor_job(
                    self.database.write_batch, None, [], events, [], [],
                )
            except Exception:
                _LOGGER.exception("Heating agent database checkpoint at shutdown failed")
        await self.queue.put(None)
        if self.worker:
            await self.worker


def _load_agent_documents() -> tuple[dict, dict]:
    root = Path(__file__).parent
    policy = json.loads((root / "agent_policy.json").read_text(encoding="utf-8"))
    invariants = json.loads((root / "safety_invariants.json").read_text(encoding="utf-8"))
    return policy, invariants


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    if DOMAIN not in config:
        return True
    cfg = CONFIG_SCHEMA(config)[DOMAIN]
    root = Path(hass.config.path("heating_observer_data"))
    if not cfg["observer_enabled"]:
        _LOGGER.warning("Passive heating observer disabled; no changes to heating control")
        if cfg["discard_diagnostic_data_on_start"]:
            if DOMAIN in hass.data:
                _LOGGER.error("Diagnostic cleanup refused: observer runtime still exists")
            else:
                try:
                    removed = await hass.async_add_executor_job(discard_observer_data, root)
                    _LOGGER.warning("Removed observer-owned diagnostic data: %s", removed)
                except (OSError, ValueError):
                    _LOGGER.exception("Diagnostic cleanup failed; observer remains disabled")
        return True
    if cfg["discard_diagnostic_data_on_start"]:
        _LOGGER.warning("Diagnostic cleanup ignored while observer is enabled")
    journal = Journal(root, cfg["site_revision"], max_bytes=cfg["journal_mb"] * 1024 * 1024)
    try:
        saved = await hass.async_add_executor_job(journal.load)
    except (OSError, ValueError):
        _LOGGER.exception("Heating observer checkpoint cannot be loaded; observer disabled")
        return False
    try:
        engine = Observer(cfg["site_revision"], saved, telemetry_gap=cfg["telemetry_gap_seconds"],
                          lead_budget=cfg["comparison_lead_seconds"])
    except (ValueError, KeyError, TypeError):
        _LOGGER.exception("Heating observer model is incompatible; keep it and select a new site_revision")
        return False

    database = AgentDatabase(root / "agent-platform.sqlite3", cfg["site_revision"],
                             bounded=cfg["bounded_database"],
                             archive=Path(cfg["archive_directory"]) if cfg["archive_directory"] else None)
    database_budget_reason = None
    try:
        await hass.async_add_executor_job(database.initialize)
    except DiagnosticBudgetExceeded as error:
        database_budget_reason = str(error)
        _LOGGER.warning("Heating agent SQLite paused: %s", error)
        database = None
    except Exception:
        _LOGGER.exception("Heating agent SQLite database unavailable; core observer will continue")
        database = None

    try:
        policy_data, invariant_data = await hass.async_add_executor_job(_load_agent_documents)
        permissions = PermissionManifest(policy_data)
    except (OSError, ValueError, TypeError):
        _LOGGER.exception("Heating agent policy documents cannot be loaded; observer disabled")
        return False

    runtime = Runtime(
        hass, cfg, engine, journal,
        permissions=permissions,
        safety_invariants=invariant_data,
        database=database,
    )
    if database_budget_reason:
        runtime.agent_storage_error = "DiagnosticBudgetExceeded"
        runtime.cached_agent_stats = {"backend": "unavailable", "reason": database_budget_reason}
    hass.data[DOMAIN] = runtime
    await runtime.start()
    await discovery.async_load_platform(hass, "sensor", DOMAIN, {}, config)
    return True

