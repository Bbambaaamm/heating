"""Offline intent model only. No HA imports, services or deployment authority."""
import unittest
from dataclasses import dataclass

@dataclass
class Intent:
    demand: bool | None = None
    authorized: bool = False
    since: float | None = None
    last_time: float | None = None

    def observe(self, demand, authorized, now):
        if self.last_time is not None and now < self.last_time:
            self.demand, self.authorized, self.since = None, False, None
            self.last_time = now
            return
        if demand is not self.demand or authorized is not self.authorized:
            self.since = now
        self.demand, self.authorized, self.last_time = demand, authorized, now

    def report(self, now):
        # Labels only: never an actuator command or physical safety assertion.
        if self.authorized is not True or self.demand is None:
            return "BLOCKED"
        if self.since is None or self.last_time is None or now < self.last_time:
            return "BLOCKED"
        delay = 120 if self.demand is True else 10
        if now - self.since < delay:
            return "PENDING"
        return "DEMAND_STABLE" if self.demand is True else "NO_DEMAND_STABLE"

class UnifiedOwnerOfflineTests(unittest.TestCase):
    def test_initial_unknown(self):
        self.assertEqual(Intent().report(0), "BLOCKED")

    def test_one_confirmed_zone_is_intent_not_flow(self):
        m = Intent()
        m.observe(True, True, 0)
        self.assertEqual(m.report(119), "PENDING")
        self.assertEqual(m.report(120), "DEMAND_STABLE")

    def test_no_demand(self):
        m = Intent()
        m.observe(False, True, 0)
        self.assertEqual(m.report(9), "PENDING")
        self.assertEqual(m.report(10), "NO_DEMAND_STABLE")

    def test_safety_preempts_and_restarts_delay(self):
        m = Intent()
        m.observe(True, True, 0)
        m.observe(True, False, 119)
        self.assertEqual(m.report(120), "BLOCKED")
        m.observe(True, True, 121)
        self.assertEqual(m.report(240), "PENDING")
        self.assertEqual(m.report(241), "DEMAND_STABLE")

    def test_unknown_feedback(self):
        m = Intent()
        m.observe(True, True, 0)
        m.observe(None, True, 120)
        self.assertEqual(m.report(121), "BLOCKED")

    def test_reversal(self):
        m = Intent()
        m.observe(True, True, 0)
        m.observe(False, True, 119)
        self.assertEqual(m.report(120), "PENDING")
        self.assertEqual(m.report(129), "NO_DEMAND_STABLE")

    def test_unchanged_report_does_not_reset(self):
        m = Intent()
        m.observe(True, True, 0)
        m.observe(True, True, 100)
        self.assertEqual(m.report(120), "DEMAND_STABLE")

    def test_unknown_authorization_blocks(self):
        m = Intent()
        m.observe(True, None, 0)
        self.assertEqual(m.report(120), "BLOCKED")

    def test_clock_reversal_blocks(self):
        m = Intent()
        m.observe(True, True, 100)
        m.observe(True, True, 50)
        self.assertEqual(m.report(200), "BLOCKED")

    def test_restart_requires_new_observation(self):
        self.assertEqual(Intent().report(1000), "BLOCKED")
