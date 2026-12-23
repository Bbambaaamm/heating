"""Offline thermostat request contract (#188), not a controller.

No Home Assistant imports, service calls, configuration loading or actuator I/O.
The returned values describe room intent, never permission to start the boiler.
"""
from dataclasses import dataclass
from enum import Enum
from math import isfinite
from typing import Mapping


ZONE_IDS = frozenset({
    "sklep_michal", "prizemi_michal", "prizemi_chodba_zachod",
    "1p_jidelna", "1p_kuchyn", "1p_koupelna", "1p_chodba", "2p_mama",
})


class Request(Enum):
    ON = "on"
    OFF = "off"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class RoomReport:
    # Must represent normal user demand (schedule, ECO, manual/boost included),
    # NOT demand manufactured by a temporary hydraulic/emergency target.
    request: Request
    observed_at: float
    normal_demand_verified: bool


@dataclass(frozen=True)
class Evidence:
    room_request: Request
    requesting_rooms: tuple[str, ...]
    unknown_rooms: tuple[str, ...]
    reported_relay: Request
    reported_safety_authorization: Request
    # This candidate never authorizes switching or certifies hydraulic flow.
    deployment_allowed: bool = False


def native_room_request(states: Mapping[str, str]) -> Request:
    """Binary demand from the eight heat-needed flags. No actuator I/O.

    Use a current snapshot. Missing, unknown and unavailable flags cannot
    request heat. Neither past requests nor boiler readings are inputs.
    """
    if set(states) - ZONE_IDS:
        raise ValueError("unexpected room identifiers")
    return Request.ON if any(states.get(z) == "on" for z in ZONE_IDS) else Request.OFF


def _finite_number(value: object) -> bool:
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def evaluate(
    reports: Mapping[str, RoomReport],
    *,
    now: float,
    max_report_age: float,
    reported_relay: Request,
    reported_safety_authorization: Request,
) -> Evidence:
    """Evaluate the OR of eight normal room-demand reports.

    One fresh, verified ON is sufficient for logical demand even if another
    room is unknown. A room without a valid request contributes no demand.
    Unknown room evidence stays visible separately in unknown_rooms.
    The replay age budget is supplied by the caller; not an OEM setting.
    Relay, safety and physical operation remain independent.
    """
    if not _finite_number(now) or not _finite_number(max_report_age) or max_report_age <= 0:
        raise ValueError("invalid replay clock/age budget")
    if not isinstance(reported_relay, Request) or not isinstance(reported_safety_authorization, Request):
        raise ValueError("relay and safety status must be explicit tri-state evidence")
    extra = set(reports) - ZONE_IDS
    if extra:
        raise ValueError("unexpected room identifiers")

    requesting = []
    unknown = []
    for zone in sorted(ZONE_IDS):
        report = reports.get(zone)
        valid = (
            isinstance(report, RoomReport)
            and report.normal_demand_verified is True
            and isinstance(report.request, Request)
            and _finite_number(report.observed_at)
            and 0 <= now - report.observed_at <= max_report_age
        )
        if not valid or report.request is Request.UNKNOWN:
            unknown.append(zone)
        elif report.request is Request.ON:
            requesting.append(zone)

    request = native_room_request({z: "on" for z in requesting})
    return Evidence(request, tuple(requesting), tuple(unknown),
                    reported_relay, reported_safety_authorization)
