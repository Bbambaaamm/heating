"""Regression cases for the non-actuating #188 request contract."""
import itertools
import unittest
from scripts.thermostat_request_contract import (
    Evidence, Request, RoomReport, ZONE_IDS, evaluate,
)

NOW = 1000
AGE = 60  # Synthetic replay budget; not a production or manufacturer setting.
ZONES = sorted(ZONE_IDS)


def reports(value=Request.OFF, at=NOW, normal=True):
    return {zone: RoomReport(value, at, normal) for zone in ZONES}


def check(values, *, now=NOW, relay=Request.OFF, safety=Request.ON):
    return evaluate(values, now=now, max_report_age=AGE,
                    reported_relay=relay, reported_safety_authorization=safety)


class NativeThermostatContract188(unittest.TestCase):
    def test_all_6561_combinations(self):
        for states in itertools.product(Request, repeat=8):
            sample = {z: RoomReport(s, NOW, True) for z, s in zip(ZONES, states)}
            expected = (Request.ON if Request.ON in states else Request.OFF)
            self.assertIs(check(sample).room_request, expected)

    def test_last_request_ends_at_schedule_boundary(self):
        sample = reports()
        sample[ZONES[0]] = RoomReport(Request.ON, NOW, True)
        self.assertIs(check(sample).room_request, Request.ON)
        sample[ZONES[0]] = RoomReport(Request.OFF, NOW + 1, True)
        self.assertIs(check(sample, now=NOW + 1).room_request, Request.OFF)

    def test_communication_loss_and_recovery(self):
        # Recorded pattern: demand ON, shared outage, restored demand.
        # Demand drops on loss. Quality still distinguishes loss from normal OFF.
        sample = reports(Request.ON)
        self.assertIs(check(sample, relay=Request.ON).room_request, Request.ON)
        lost = check({}, relay=Request.UNKNOWN, safety=Request.UNKNOWN)
        self.assertIs(lost.room_request, Request.OFF)
        self.assertEqual(len(lost.unknown_rooms), 8)
        self.assertFalse(lost.deployment_allowed)
        self.assertIs(check(sample, now=NOW+94).room_request, Request.OFF)
        fresh = reports(Request.ON, at=NOW+94)
        self.assertIs(check(fresh, now=NOW+94).room_request, Request.ON)

    def test_support_target_cannot_create_user_request(self):
        sample = reports()
        sample[ZONES[0]] = RoomReport(Request.ON, NOW, False)
        result = check(sample)
        self.assertIs(result.room_request, Request.OFF)
        self.assertEqual(result.requesting_rooms, ())
        self.assertIn(ZONES[0], result.unknown_rooms)

    def test_real_request_during_auxiliary_support(self):
        sample = reports()
        sample[ZONES[0]] = RoomReport(Request.ON, NOW, False)
        sample[ZONES[1]] = RoomReport(Request.ON, NOW, True)
        result = check(sample)
        self.assertIs(result.room_request, Request.ON)
        self.assertEqual(result.requesting_rooms, (ZONES[1],))

    def test_invalid_reports_keep_missing_evidence_and_contribute_no_demand(self):
        for bad in (None, RoomReport(Request.ON, NOW-AGE-1, True),
                    RoomReport(Request.ON, NOW+1, True),
                    RoomReport(Request.ON, float("nan"), True),
                    RoomReport("on", NOW, True),
                    RoomReport(Request.ON, NOW, 1)):
            with self.subTest(bad=bad):
                sample = reports()
                sample[ZONES[0]] = bad
                self.assertIs(check(sample).room_request, Request.OFF)
                self.assertIn(ZONES[0], check(sample).unknown_rooms)

    def test_boundary_and_expired_off(self):
        boundary = check(reports(at=NOW-AGE))
        expired = check(reports(at=NOW-AGE-1))
        self.assertIs(boundary.room_request, Request.OFF)
        self.assertEqual(boundary.unknown_rooms, ())
        self.assertIs(expired.room_request, Request.OFF)
        self.assertEqual(set(expired.unknown_rooms), ZONE_IDS)

    def test_missing_room_and_unexpected_room(self):
        sample = reports()
        del sample[ZONES[0]]
        self.assertIs(check(sample).room_request, Request.OFF)
        self.assertEqual(check(sample).unknown_rooms, (ZONES[0],))
        with self.assertRaises(ValueError):
            check({"not-a-zone": RoomReport(Request.ON, NOW, True)})

    def test_safety_and_relay_are_separate_from_demand(self):
        for relay, safety in itertools.product(Request, repeat=2):
            result = check(reports(Request.ON), relay=relay, safety=safety)
            self.assertIs(result.room_request, Request.ON)
            self.assertIs(result.reported_relay, relay)
            self.assertIs(result.reported_safety_authorization, safety)
            self.assertFalse(result.deployment_allowed)
        self.assertNotIn("command", Evidence.__dataclass_fields__)

    def test_invalid_clock_rejected(self):
        for now, budget in ((float("inf"), AGE), (NOW, 0), (NOW, -1), (NOW, True)):
            with self.assertRaises(ValueError):
                evaluate(reports(), now=now, max_report_age=budget,
                         reported_relay=Request.ON, reported_safety_authorization=Request.ON)
