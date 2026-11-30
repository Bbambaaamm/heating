"""Offline WW candidates. No HA connection, service call, or causal model.

Historical matches establish proposed command timing only. Device movement,
physical flow and counterfactual fault prevention are deliberately unmodelled.
"""
from __future__ import annotations

from copy import deepcopy
from math import isfinite

EARLY = "ww_early_relief_candidate"
ENABLE = "input_boolean.heating_ww_early_relief_enable"
EPISODE = "input_boolean.heating_ww_early_relief_episode"
WW = ["binary_sensor.boiler_ww3wayvalve", "binary_sensor.boiler_wwcharging",
      "binary_sensor.boiler_tapwateractive"]


def number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if isfinite(value) else None


def warm_ww(episode, threshold=60):
    """At onset, using only preceding reports; unknown/future data cannot pass."""
    temp = number(episode.get("temperature_at_onset"))
    age = number(episode.get("temperature_age_s"))
    def recently_active(kind):
        state = episode.get(kind+"_state_at_onset")
        age = number(episode.get(kind+"_transition_age_s"))
        return state == "on" or (state == "off" and age is not None and 0 <= age <= 10)
    return (recently_active("relay") and recently_active("burn")
            and temp is not None and temp > threshold
            and age is not None and 0 <= age <= 30)


def rising_after_stop(episode, rate=5, threshold=60):
    """First observed >threshold and >=rate K/min after reported stops.

    The lookback is 20-40 s, the horizon is 180 s from WW. Query-boundary
    synthetic states and unavailable reports cannot provide slope evidence.
    """
    onset = episode["started_at"]
    samples = episode["samples"]
    for i, row in enumerate(samples):
        if not onset <= row["t"] <= onset + 180 or row.get("boundary"):
            continue
        current = number(row.get("temperature"))
        if current is None or current <= threshold:
            continue
        # Most recent preceding sample at least 20 s old. Never fill backwards.
        prior = next((x for x in reversed(samples[:i]) if x["t"] <= row["t"]-20), None)
        if not prior or prior.get("boundary"):
            continue
        previous = number(prior.get("temperature"))
        elapsed = row["t"]-prior["t"]
        if previous is None or not 20 <= elapsed <= 40:
            continue
        slope = (current-previous)*60/elapsed
        if (slope >= rate and row.get("burn") == "off"
                and row.get("pump") == "off"):
            return row["t"]
    return None


def evaluate(episodes, *, threshold=60, rate=5, lead_budget=60):
    """Exploratory episode counts; absence of a code is not a false alarm."""
    result = {}
    for name in ("warm_ww", "rising_after_stop", "combined"):
        rows = []
        for episode in episodes:
            warm = warm_ww(episode, threshold)
            rising = rising_after_stop(episode, rate)
            proposed = (episode["started_at"] if warm else None) if name == "warm_ww" else rising
            if name == "combined" and not warm:
                proposed = None
            faults = episode["faults"]  # Labels are read only AFTER candidate selection.
            overheat = next((f["t"] for f in faults if f["code"] == "2965"), None)
            lead = overheat-proposed if overheat is not None and proposed is not None else None
            rows.append({"episode": episode["id"], "proposed_at": proposed,
                         "has_code_5m": bool(faults), "lead_2965_s": lead,
                         "timely_2965": lead is not None and lead >= lead_budget})
        result[name] = {
            "episodes": len(rows), "commands": sum(r["proposed_at"] is not None for r in rows),
            "commands_without_code_5m": sum(r["proposed_at"] is not None and not r["has_code_5m"] for r in rows),
            "overheats": sum(any(f["code"] == "2965" for f in e["faults"]) for e in episodes),
            "matched_overheats": sum(r["lead_2965_s"] is not None for r in rows),
            "timely_overheats": sum(r["timely_2965"] for r in rows), "rows": rows,
        }
    return result


def build_candidate(source, *, threshold=60, hold_seconds=180):
    """Build an OFFLINE replacement of the existing owner, never a second owner.

    Not installed by any loader. Both UI helper contracts must be prepared
    before a separately approved deployment; the enable helper defaults OFF.
    """
    if not isinstance(hold_seconds, int) or not 0 < hold_seconds < 600:
        raise ValueError("Hold must fit within the existing ten-minute historical lock")
    if number(threshold) is None or not 5 <= threshold < 72:
        raise ValueError("Early threshold must precede the unchanged thermal guard")
    candidate = deepcopy(source)
    candidate["description"] = ("OFFLINE ONLY / NOT VALIDATED. " + source.get("description", ""))
    candidate.setdefault("trace", {})["stored_traces"] = 30
    candidate["trigger"].append({"trigger": "state", "entity_id": WW,
                                 "from": "off", "to": "on", "id": EARLY})
    # An OFF report can arrive just before WW: use current explicit state and
    # actual transition age, not last_updated (which attributes can refresh).
    recent = """{% set ns = namespace(ok=true) %}
{% for e in ['switch.kotel_rele_spinac','binary_sensor.boiler_burngas'] %}
{% if not (is_state(e,'on') or (is_state(e,'off') and
0 <= as_timestamp(now()) - as_timestamp(states[e].last_changed) <= 10)) %}
{% set ns.ok=false %}{% endif %}{% endfor %}
{{ ns.ok and has_value('sensor.boiler_heatblock') and
0 <= as_timestamp(now()) - as_timestamp(states.sensor.boiler_heatblock.last_reported) <= 30 }}"""
    gate = {"condition": "or", "conditions": [
        {"condition": "not", "conditions": [{"condition": "trigger", "id": EARLY}]},
        {"condition": "and", "conditions": [
            {"condition": "state", "entity_id": ENABLE, "state": "on"},
            {"condition": "state", "entity_id": "input_select.heating_flow_state_v4", "state": "NORMAL"},
            {"condition": "state", "entity_id": "input_boolean.heating_service_mode", "state": "off"},
            {"condition": "state", "entity_id": "sensor.system_bus_status", "state": "connected"},
            {"condition": "state", "entity_id": "binary_sensor.heating_boiler_fault_clear", "state": "on"},
            {"condition": "state", "entity_id": EPISODE, "state": "off"},
            {"condition": "numeric_state", "entity_id": "sensor.boiler_heatblock", "above": threshold},
            {"condition": "template", "value_template": recent},
        ]},
    ]}
    candidate.setdefault("condition", []).append(gate)
    def flag(action):
        return {"action": "input_boolean."+action, "target": {"entity_id": EPISODE}}
    entry = next(step for step in candidate["action"]
                 if any(c.get("condition") == "trigger" and "fault_2964" in c.get("id", [])
                        for c in step.get("if", [])))
    entry["if"][0]["id"].append(EARLY)
    entry["then"].insert(0, {"if": [{"condition": "trigger", "id": EARLY}],
                              "then": [flag("turn_on")], "else": [flag("turn_off")]})
    # A thirty-second WW pulse must not close the heads before the late peak.
    hold = {"condition": "or", "conditions": [
        {"condition": "state", "entity_id": EPISODE, "state": "off"},
        {"condition": "and", "conditions": [
            {"condition": "state", "entity_id": EPISODE, "state": "on"},
            *[{"condition": "state", "entity_id": entity, "state": "off"} for entity in WW],
            {"condition": "template", "value_template":
             "{{ (state_attr('input_datetime.heating_flow_relief_started_at','timestamp') | float(0)) > 0 and "
             "as_timestamp(now()) - (state_attr('input_datetime.heating_flow_relief_started_at','timestamp') | float(0)) >= "
             + str(hold_seconds)+" }}"},
        ]},
    ]}
    changed = 0
    def walk(obj):
        nonlocal changed
        if isinstance(obj, list):
            for item in list(obj):
                walk(item)
                if (isinstance(item, dict) and item.get("action") == "input_select.select_option"
                        and item.get("target", {}).get("entity_id") == "input_select.heating_flow_state_v4"
                        and item.get("data", {}).get("option") == "NORMAL"):
                    obj.insert(obj.index(item)+1, flag("turn_off"))
        elif isinstance(obj, dict):
            conditions = obj.get("if", [])
            if (any(x.get("condition") == "numeric_state" and x.get("entity_id") == "sensor.boiler_heatblock"
                    and x.get("below") == 60 for x in conditions)
                    and any(x.get("condition") == "state" and x.get("entity_id") == "binary_sensor.boiler_burngas"
                            for x in conditions)
                    and any(x.get("condition") == "or" for x in conditions)):
                conditions.append(deepcopy(hold)); changed += 1
            for value in list(obj.values()):
                walk(value)
    walk(candidate["action"])
    if changed != 1:
        raise ValueError("Source cooling gate changed; review integration before building")
    replacements = {
        "Potvrzeny alespoň dvě nouzové průtokové cesty.":
        "Dvě TRV hlásí cíl a změnu motorických kroků. Fyzický průtok není změřen.",
        "Kotel je bezpečně vypnutý. Hlavice jsou dočasně otevřené pro odvod tepla. Po poklesu bloku pod 60 °C V4 automaticky vrátí všechny zóny do normálního režimu.":
        "Externí topný požadavek je vypnutý; TRV dostaly povel k otevření. Fyzický průtok není změřen. Návrat řídí teplota, stav poruchy a případný časový odstup po WW.",
    }
    def wording(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key == "message" and isinstance(value, str):
                    obj[key] = replacements.get(value, value)
                else: wording(value)
        elif isinstance(obj, list):
            for value in obj: wording(value)
    wording(candidate)
    return candidate
