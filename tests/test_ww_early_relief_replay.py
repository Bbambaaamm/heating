"""Temporal integrity of the WW exploration; no physical outcome simulation."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from heating.analysis.ww_early_relief import evaluate, number, rising_after_stop, warm_ww, build_candidate

ROOT = Path(__file__).resolve().parents[1]


class WWReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.episodes = json.loads((ROOT / "docs/ww-early-relief-cohort-2026-11-30.json").read_text())["episodes"]

    def test_historical_cohort_is_reproduced_without_claiming_a_prevented_fault(self):
        self.assertEqual(len(self.episodes), 122)
        result = evaluate(self.episodes)
        self.assertEqual(result["warm_ww"]["commands"], 60)
        self.assertEqual(result["warm_ww"]["commands_without_code_5m"], 52)
        self.assertEqual(result["warm_ww"]["matched_overheats"], 8)
        self.assertEqual(result["rising_after_stop"]["timely_overheats"], 3)
        self.assertNotIn("prevented_faults", result["warm_ww"])

    def test_labels_cannot_change_proposed_command_times(self):
        altered = deepcopy(self.episodes)
        for row in altered:
            row["faults"] = []
        before = evaluate(self.episodes)
        after = evaluate(altered)
        for name in before:
            self.assertEqual([r["proposed_at"] for r in before[name]["rows"]],
                             [r["proposed_at"] for r in after[name]["rows"]])

    def test_unknown_boundary_freshness_and_future_reports_cannot_pass(self):
        e = deepcopy(next(e for e in self.episodes if warm_ww(e)))
        for value in [None, -1, 31]:
            e["temperature_age_s"] = value
            self.assertFalse(warm_ww(e))

    def test_nonfinite_temperature_does_not_become_a_valid_condition(self):
        for value in [None, "unknown", "unavailable", "nan", "inf", float("nan")]:
            self.assertIsNone(number(value))

    def test_an_old_off_state_cannot_be_called_recent_heating(self):
        e=deepcopy(next(e for e in self.episodes if warm_ww(e)))
        e["burn_state_at_onset"]="off"
        e["burn_transition_age_s"]=11
        self.assertFalse(warm_ww(e))
        e["burn_transition_age_s"]=1
        self.assertTrue(warm_ww(e))

    def test_candidate_parameters_cannot_silently_extend_historical_lock(self):
        for hold in [0,600,900]:
            with self.assertRaises(ValueError):build_candidate({},hold_seconds=hold)
        for threshold in [72,float('nan')]:
            with self.assertRaises(ValueError):build_candidate({},threshold=threshold)

    def test_no_slope_across_query_boundary_or_missing_temperature(self):
        e = {"started_at": 100, "samples": [
            {"t": 100, "temperature": 50, "boundary": True},
            {"t": 120, "temperature": 70, "burn": "off", "pump": "off"}]}
        self.assertIsNone(rising_after_stop(e))
        e["samples"][0] = {"t": 100, "temperature": "unavailable"}
        self.assertIsNone(rising_after_stop(e))

    def test_slope_needs_reported_burner_and_pump_off_and_bounded_lookback(self):
        e = {"started_at": 100, "samples": [
            {"t": 100, "temperature": 50},
            {"t": 120, "temperature": 70, "burn": "off", "pump": "off"}]}
        self.assertEqual(rising_after_stop(e), 120)
        e["samples"][1]["pump"] = "on"
        self.assertIsNone(rising_after_stop(e))
        e["samples"][1]["pump"] = "off"
        e["samples"][1]["t"] = 150
        self.assertIsNone(rising_after_stop(e))
