"""Bound the HA software latch; never write Bosch parameters or force a relay ON."""
from copy import deepcopy

FLOW = "input_select.heating_flow_state_v4"
LOCK = "input_boolean.heating_flow_relief_lockout"
TIMER = "timer.heating_lockout_limit_10m"
EVENT = "heating_flow_v4_lockout_expired"
MASTER = "input_boolean.topny_system_enable"


def state(entity, value):
    return {"condition": "state", "entity_id": entity, "state": value}


def call(action, entity, **data):
    result = {"action": action, "target": {"entity_id": entity}}
    if data:
        result["data"] = data
    return result


def blocked():
    return {"condition": "or", "conditions": [
        state(LOCK, "on"), state(FLOW, ["EMERGENCY_COOLING", "RESTORING", "HARD_LOCKOUT"])
    ]}


def manager():
    release = [
        call("input_boolean.turn_off", LOCK),
        # Never cancel the in-progress two-batch emergency opening. The periodic
        # owner detects the expired incident after that opening has finished.
        {"if": [{"condition": "or", "conditions": [
            {"condition": "not", "conditions": [state(FLOW, "EMERGENCY_COOLING")]},
            {"condition": "numeric_state", "entity_id": "automation.topeni_flow_relief_pred_restartem_horaku", "attribute": "current", "below": 1},
        ]}], "then": [{"event": EVENT}]},
    ]
    return {
        "id": "heating_lockout_limit_10m_v1",
        "alias": "Topení – automatické zrušení zámku do 10 minut",
        "description": "Deset minut od prvního zablokování. Přechody stavů časovač neprodlužují. Obnovený aktivní časovač pokračuje; při startu/reloadu s blokací a neaktivním časovačem se zámek zruší hned. Vypršení nezávisí na fault-clear. Relé zapíná výhradně původní regulace se všemi svými kontrolami.",
        "mode": "queued", "max": 20, "initial_state": True,
        "trigger": [
            {"trigger": "state", "entity_id": LOCK, "to": "on", "id": "blocked"},
            {"trigger": "state", "entity_id": LOCK, "to": "off", "id": "clear"},
            *[{"trigger": "state", "entity_id": FLOW, "to": s, "id": "blocked"}
              for s in ["EMERGENCY_COOLING", "RESTORING", "HARD_LOCKOUT"]],
            {"trigger": "state", "entity_id": FLOW, "to": "NORMAL", "id": "clear"},
            {"trigger": "event", "event_type": "timer.finished", "event_data": {"entity_id": TIMER}, "id": "expired"},
            {"trigger": "homeassistant", "event": "start", "id": "startup"},
            {"trigger": "event", "event_type": "automation_reloaded", "id": "reload"},
        ],
        "condition": [],
        "action": [{"choose": [
            {"conditions": [{"condition": "trigger", "id": "expired"}, blocked()],
             "sequence": deepcopy(release)},
            {"conditions": [{"condition": "trigger", "id": ["startup", "reload"]}, blocked(),
                            {"condition": "not", "conditions": [state(TIMER, "active")]}],
             "sequence": deepcopy(release)},
            {"conditions": [{"condition": "trigger", "id": "blocked"}, blocked(), state(TIMER, "idle"),
                            {"condition": "template", "value_template":
                             "{{ (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) > 0 and as_timestamp(now()) - (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) < 600 }}"}],
             "sequence": [call("timer.start", TIMER, duration="00:10:00")]},
        ], "default": [{"if": [{"condition": "not", "conditions": [blocked()]}, state(TIMER, "active")],
                         "then": [call("timer.cancel", TIMER)]}]}],
    }


def expiry_handler():
    due = "{{ is_state('timer.heating_lockout_limit_10m', 'idle') and (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) > 0 and as_timestamp(now()) - (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) >= 600 }}"
    return {
        "alias": "Zámek končí po 10 minutách, obnova pokračuje do ověření",
        "if": [{"condition": "or", "conditions": [
            {"condition": "trigger", "id": "lockout_expired"},
            {"condition": "and", "conditions": [
                state(FLOW, ["EMERGENCY_COOLING", "RESTORING", "HARD_LOCKOUT"]),
                {"condition": "template", "value_template": due},
            ]},
        ]}],
        "then": [
            call("input_boolean.turn_off", LOCK),
            {"if": [state(FLOW, "HARD_LOCKOUT")], "then": [
                call("input_boolean.turn_on", "input_boolean.heating_fault_recovery_pending"),
                call("input_select.select_option", FLOW, option="RESTORING"),
            ]},
            {"action": "logbook.log", "data": {"name": "Topení – konec časového zámku", "entity_id": LOCK,
                "message": "Desetiminutový zámek vypršel. Nouzové chlazení nebo ověřování obnovy pokračuje; relé zůstává OFF až do bezpečného dokončení."}, "continue_on_error": True},
        ],
    }


def expired_unverified_guard():
    return {"if": [{"condition": "template", "value_template":
            "{{ is_state('timer.heating_lockout_limit_10m', 'idle') and (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) > 0 and as_timestamp(now()) - (state_attr('input_datetime.heating_flow_relief_started_at', 'timestamp') | float(0)) >= 600 }}"}],
        "then": [
            call("input_boolean.turn_on", "input_boolean.heating_fault_recovery_pending"),
            {"action": "persistent_notification.create", "data": {
                "notification_id": "heating_flow_v4_recovery_wait",
                "title": "Topení – obnova čeká na potvrzení",
                "message": "Časový zámek vypršel, ale hlavice nebo průtokové cesty nejsou potvrzené. Relé zůstává OFF; další minutový impuls obnovu znovu ověří."}},
            {"stop": "Obnova není potvrzená; po vypršení časového zámku zůstává RESTORING."},
        ]}

def patch_flow(original):
    result = deepcopy(original)
    triggers = "triggers" if "triggers" in result else "trigger"
    actions = "actions" if "actions" in result else "action"
    if any(t.get("id") == "lockout_expired" for t in result[triggers]):
        raise ValueError("Already patched")
    result[triggers].append({"trigger": "event", "event_type": EVENT, "id": "lockout_expired"})
    # Preserve the opening sequence's positions and all native hazard triggers.
    result[actions].insert(4, expiry_handler())
    # The manager observes EMERGENCY_COOLING immediately; publish the fresh
    # incident timestamp first so it never sees the previous incident's age.
    opening = next(step["then"] for step in result[actions] if any(
        action.get("action") == "input_select.select_option" and
        action.get("data", {}).get("option") == "EMERGENCY_COOLING"
        for action in step.get("then", [])
    ))
    stamp_index = next(i for i, action in enumerate(opening) if
        action.get("target", {}).get("entity_id") ==
        "input_datetime.heating_flow_relief_started_at")
    # Unknown motor telemetry cannot serve as proof of movement. A high
    # sentinel keeps the other valid zones usable while this zone fails closed.
    baseline = next(action["variables"] for action in opening if
        "baselines" in action.get("variables", {}))
    baseline["baselines"] = baseline["baselines"].replace(
        "|int", "|int(2147483647)")
    stamp = opening.pop(stamp_index)
    state_index = next(i for i, action in enumerate(opening) if
        action.get("action") == "input_select.select_option" and
        action.get("data", {}).get("option") == "EMERGENCY_COOLING")
    opening.insert(state_index, stamp)
    restoring = next(step["then"] for step in result[actions] if any(
        c.get("entity_id") == FLOW and c.get("state") == "RESTORING"
        for c in step.get("if", [])
    ))
    fallback = next(step["default"] for step in restoring if "choose" in step)
    lock_index = next(i for i, step in enumerate(fallback) if
        step.get("target", {}).get("entity_id") == LOCK and
        step.get("action") == "input_boolean.turn_on")
    fallback.insert(lock_index, expired_unverified_guard())
    emergency = next(step["then"] for step in result[actions] if any(
        "elapsed" in action.get("variables", {})
        for action in step.get("then", [])
    ))
    path_timeout = next(step for step in emergency if any(
        "elapsed >= 120" in c.get("value_template", "")
        for c in step.get("if", [])
    ))
    path_timeout["if"].append({
        "condition": "template", "value_template": "{{ elapsed < 600 }}",
    })
    cooled = next(step for step in emergency if any(
        c.get("entity_id") == "sensor.boiler_heatblock"
        and c.get("condition") == "numeric_state" and c.get("below") == 60
        for c in step.get("if", [])
    ))
    paths = next(c["conditions"] for c in cooled["if"] if c.get("condition") == "or")
    paths.append({"condition": "template", "value_template":
        "{{ elapsed >= 600 and is_state('timer.heating_lockout_limit_10m', 'idle') }}"})
    result["description"] += " Oprava 2026-10-24: softwarový zámek vždy vyprší do 10 minut; aktivní přehřátí/porucha zůstávají nezávislou překážkou normálního startu."
    return result
