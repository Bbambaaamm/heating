"""Static boundary and exhaustive replay of the actual HA package in #188."""
import itertools
from pathlib import Path
import unittest

import yaml
from scripts.thermostat_request_contract import ZONE_IDS, Request, native_room_request

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / "profiles/thermostat/room_request.yaml"
RELAY = "switch.kotel_rele_spinac"
MODE = "input_select.topny_rezim"
MASTER = "input_boolean.topny_system_enable"
SERVICE = "input_boolean.heating_service_mode"
ROOMS = {f"binary_sensor.{z}_potrebne_teplo": z for z in ZONE_IDS}
STATES = ("on", "off", "unknown", "unavailable")


def matches(test, states):
    """Only implement the two native condition types allowed by this profile."""
    if test["condition"] == "or":
        return any(matches(c, states) for c in test["conditions"])
    if test["condition"] != "state":
        raise ValueError(test)
    expected = test["state"]
    return states.get(test["entity_id"]) in (expected if isinstance(expected, list) else [expected])


class ThermostatPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pkg = yaml.safe_load(PROFILE.read_text(encoding="utf-8"))
        cls.row, = cls.pkg["automation"]
        cls.decision, = cls.row["action"]
        cls.yes, = cls.decision["choose"]

    def output(self, states):
        yes = all(matches(c, states) for c in self.yes["conditions"])
        gate, call = self.yes["sequence"] if yes else self.decision["default"]
        return call["service"] if matches(gate, states) else None

    def test_isolated_and_not_auto_loaded(self):
        source = (ROOT / "configuration.yaml").read_text(encoding="utf-8")
        self.assertIn("!include_dir_named heating", source)
        self.assertNotIn("profiles/thermostat", source)
        self.assertNotIn(self.row["id"], (ROOT / "automations.yaml").read_text(encoding="utf-8"))
        self.assertEqual(set(self.pkg), {"automation"})
        self.assertEqual(set(self.row), {"id", "alias", "description", "mode", "max", "trigger", "action"})
        self.assertEqual(self.row["mode"], "queued")

    def test_only_approved_reads_and_relay_writes(self):
        edges, startup, reload = self.row["trigger"]
        self.assertEqual(set(edges), {"platform", "entity_id", "to"})
        self.assertEqual(edges["platform"], "state")
        self.assertIsNone(edges["to"])
        self.assertCountEqual(edges["entity_id"], [*ROOMS, MODE, MASTER, SERVICE, RELAY])
        self.assertEqual(startup, {"platform": "homeassistant", "event": "start"})
        self.assertEqual(reload, {"platform": "event", "event_type": "automation_reloaded"})
        self.assertEqual(set(self.decision), {"choose", "default"})
        self.assertEqual(set(self.yes), {"conditions", "sequence"})
        mode, master, service, demand = self.yes["conditions"]
        self.assertEqual(mode, dict(condition="state", entity_id=MODE, state=["Auto", "Eco", "Boost"]))
        self.assertEqual(master, dict(condition="state", entity_id=MASTER, state="on"))
        self.assertEqual(service, dict(condition="state", entity_id=SERVICE, state="off"))
        self.assertEqual(set(demand), {"condition", "conditions"})
        self.assertEqual(demand["condition"], "or")
        self.assertCountEqual(demand["conditions"], [
            dict(condition="state", entity_id=e, state="on") for e in ROOMS])
        for steps, previous, desired in ((self.yes["sequence"], "off", "on"),
                                         (self.decision["default"], "on", "off")):
            self.assertEqual(steps, [
                dict(condition="state", entity_id=RELAY, state=previous),
                dict(service="switch.turn_" + desired, target={"entity_id": RELAY})])

    def test_all_65536_snapshots_both_relay_states(self):
        counts = {"on": 0, "off": 0}
        for values in itertools.product(STATES, repeat=len(ROOMS)):
            request = "on" if "on" in values else "off"
            counts[request] += 1
            self.assertEqual(native_room_request(dict(zip(ROOMS.values(), values))), Request(request))
            s = {**dict(zip(ROOMS, values)), MODE: "Eco", MASTER: "on", SERVICE: "off"}
            for previous in ("on", "off"):
                s[RELAY] = previous
                expected = None if request == previous else "switch.turn_" + request
                self.assertEqual(self.output(s), expected, s)
        self.assertEqual(counts, {"on": 58975, "off": 6561})

    def test_operator_controls_and_missing_entities(self):
        for mode, master, service, relay, room in itertools.product(
                ("Auto", "Eco", "Boost", "Off", "unknown", "unavailable", None),
                (*STATES, None), (*STATES, None), (*STATES, None), (*STATES, None)):
            s = {MODE: mode, MASTER: master, SERVICE: service, RELAY: relay, next(iter(ROOMS)): room}
            permitted = mode in ("Auto", "Eco", "Boost") and master == "on" and service == "off"
            expected = "on" if permitted and room == "on" else "off"
            cmd = "switch.turn_" + expected if relay in ("on", "off") and relay != expected else None
            self.assertEqual(self.output({k: v for k, v in s.items() if v is not None}), cmd, s)
