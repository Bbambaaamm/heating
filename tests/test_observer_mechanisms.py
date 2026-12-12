import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location("mechanisms",Path(__file__).resolve().parents[1]/"custom_components/heating_observer/mechanisms.py")
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class MechanismTests(unittest.TestCase):
    def test_missing_is_unknown(self):
        self.assertEqual(m.classify({"t":100,"prelude":[]})["labels"],["UNKNOWN"])
    def test_ww_ignition_overlap(self):
        r=m.classify({"t":100,"prelude":[{"t":80,"gas":False},{"t":90,"gas":True,"dhw":True,"relay":False}]})
        self.assertEqual(set(r["labels"]),{"WW","IGNITION"})
        self.assertFalse(r["actuator_control"])
        self.assertEqual(r["root_cause"],"UNKNOWN")
    def test_gap_does_not_invent_edge(self):
        self.assertNotIn("IGNITION",m.classify({"t":100,"prelude":[{"t":10,"gas":False},{"t":90,"gas":True}]})["labels"])
    def test_coast_uses_fresh_post_stop_reports(self):
        rows=[{"t":70,"gas":True},{"t":80,"gas":False,"block":50,"block_reported_at":80},{"t":90,"gas":False,"block":60,"block_reported_at":90}]
        self.assertIn("COAST",m.classify({"t":100,"prelude":rows})["labels"])
        rows[-1]["block_reported_at"]=80
        self.assertNotIn("COAST",m.classify({"t":100,"prelude":rows})["labels"])
    def test_proxy_is_not_physical_flow(self):
        r=m.classify({"t":100,"prelude":[{"t":95,"zones":{"a":{"state":"heat","pi":20}}}]})
        self.assertIn("HYDRAULIC_PROXY",r["labels"])
        self.assertFalse(r["evidence"][-1]["physical_flow_confirmed"])
    def test_future_and_bad_quality_excluded(self):
        self.assertEqual(m.classify({"t":100,"prelude":[{"t":101,"dhw":True},{"t":95,"dhw":True,"quality":["gap"]}]})["labels"],["UNKNOWN"])
