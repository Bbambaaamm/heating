"""Offline demand timing model; never connected to HA or a relay.
Existing safety owners remain unchanged. This is not a deployable controller.
"""
import unittest

class DemandShadow:
    def __init__(self):
        self.demand = None
        self.since = None

    def observe(self, demand, now):
        if demand != self.demand:
            self.demand = demand
            self.since = now

    def report(self, now):
        if self.demand is None or self.since is None:
            return "unknown"
        delay = 120 if self.demand else 10
        return "stable" if now - self.since >= delay else "pending"

class TestDemandShadow(unittest.TestCase):
    def test_on_delay(self):
        m = DemandShadow()
        m.observe(True, 0)
        self.assertEqual(m.report(119), "pending")
        self.assertEqual(m.report(120), "stable")

    def test_off_delay(self):
        m = DemandShadow()
        m.observe(False, 0)
        self.assertEqual(m.report(9), "pending")
        self.assertEqual(m.report(10), "stable")

    def test_attribute_updates_do_not_restart(self):
        m = DemandShadow()
        m.observe(True, 0)
        m.observe(True, 100)
        self.assertEqual(m.report(120), "stable")

    def test_reversal_restarts(self):
        m = DemandShadow()
        m.observe(True, 0)
        m.observe(False, 119)
        self.assertEqual(m.report(120), "pending")
        self.assertEqual(m.report(129), "stable")

    def test_unknown_invalidates_observation(self):
        m = DemandShadow()
        m.observe(True, 0)
        m.observe(None, 119)
        self.assertEqual(m.report(120), "unknown")
        m.observe(True, 121)
        self.assertEqual(m.report(240), "pending")
