"""Display contract for the eight-head thermostat, including embedded Lovelace code."""

import json
from pathlib import Path
import unittest


DASHBOARDS = Path(__file__).resolve().parents[1] / "heating" / "ui" / "dashboards"
ZONES = ("sklep_michal", "prizemi_michal", "prizemi_chodba_zachod", "1p_jidelna",
         "1p_kuchyn", "1p_koupelna", "1p_chodba", "2p_mama")
REQUESTS = {"binary_sensor." + z + "_potrebne_teplo" for z in ZONES}


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


class ThermostatDashboardTest(unittest.TestCase):
    def test_retired_inputs_absent_even_in_custom_cards(self):
        for file in ("lovelace_overview_views.json", "lovelace_heating_panel.json",
                     "topeni_porovnani.json", "lovelace_boiler_pro.json"):
            raw = (DASHBOARDS / file).read_text(encoding="utf-8")
            for token in ("binary_sensor.zona_", "sensor.zona_", "kotel_should_be_on",
                          "kotel_aktivni_zony_pocet", "kotel_threshold_", "kotel_effective_",
                          "kotel_poptavka_", "kotel_min_", "heating_flow_", "heating_core_v4",
                          "heating_lockout_", "heating_dispatch_inputs", "heating_central_dispatch",
                          "heating_startup_reconcile_guard", "pi_heating_demand", "flow v4",
                          "hard_lockout", "ok and request", "heating_boiler_fault_clear"):
                with self.subTest(file=file, token=token):
                    self.assertFalse(token in raw.lower())

    def test_request_history_and_rendering(self):
        for file in ("lovelace_overview_views.json", "lovelace_heating_panel.json",
                     "topeni_porovnani.json"):
            raw = (DASHBOARDS / file).read_text(encoding="utf-8")
            cards = list(objects(json.loads(raw)))
            histories = [{item.get("entity") if isinstance(item, dict) else item
                          for item in c.get("entities", [])}
                         for c in cards if c.get("type") == "history-graph"]
            with self.subTest(file=file):
                self.assertTrue(any(REQUESTS <= ids for ids in histories))
                self.assertIn("req=='on'", raw)
                self.assertIn("ns.unknown", raw)
                self.assertIn("sensor.danfoss_etrv0103_lqi_6", raw)
            if file == "topeni_porovnani.json":
                for z in ZONES:
                    self.assertIn("request = states('binary_sensor." + z + "_potrebne_teplo')", raw)
                continue
            bubbles = [c["styles"] for c in cards if isinstance(c.get("styles"), str)
                       and "function zoneStatus(" in c["styles"]]
            self.assertEqual(len(bubbles), 8)
            for style in bubbles:
                self.assertIn("state('binary_sensor.' + z + '_potrebne_teplo')", style)
                self.assertIn("req==='on' ? 'Žádá teplo'", style)
            if file == "lovelace_heating_panel.json":
                visuals = {c["entity"]: c for c in cards if "const vote=" in
                           str((c.get("custom_fields") or {}).get("visual", "")) and "entity" in c}
                self.assertEqual(set(visuals), {"climate." + z for z in ZONES})
                for z in ZONES:
                    c = visuals["climate." + z]
                    req = "binary_sensor." + z + "_potrebne_teplo"
                    self.assertIn(req, c["triggers_update"])
                    self.assertIn(req, c["custom_fields"]["visual"])
