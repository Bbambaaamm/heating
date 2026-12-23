"""Offline review contract only; no actuator commands or runtime controller."""
import unittest

def review_ready(evidence):
    required = ("physical_flow", "oem_review", "owner_inventory",
                "live_source_parity", "historical_replay",
                "fault_tests", "recovery_tests", "independent_review")
    return all(evidence.get(key) is True for key in required)

class ArchitectureReviewTests(unittest.TestCase):
    def test_missing_evidence_blocks_review(self):
        self.assertFalse(review_ready({}))
    def test_demand_is_not_flow(self):
        self.assertFalse(review_ready({"zone_demand": True}))
    def test_ci_is_not_safety_approval(self):
        self.assertFalse(review_ready({"ci_pass": True}))
    def test_each_gate_required(self):
        keys = ("physical_flow", "oem_review", "owner_inventory",
                "live_source_parity", "historical_replay",
                "fault_tests", "recovery_tests", "independent_review")
        for missing in keys:
            with self.subTest(missing=missing):
                self.assertFalse(review_ready({k: True for k in keys if k != missing}))
    def test_unknown_is_not_confirmation(self):
        self.assertFalse(review_ready({"physical_flow": None}))
