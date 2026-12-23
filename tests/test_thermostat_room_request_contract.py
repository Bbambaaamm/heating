"""Offline tests of the binary request only. No commands or simulated starts."""
import itertools
import unittest
from scripts.thermostat_request_contract import Request, ZONE_IDS, native_room_request


class RoomRequestContract(unittest.TestCase):
    def test_entire_home_assistant_state_space(self):
        names = sorted(ZONE_IDS)
        self.assertEqual(len(names), 8)
        counts = {Request.ON: 0, Request.OFF: 0}
        for states in itertools.product(("on", "off", "unknown", "unavailable"), repeat=8):
            got = native_room_request(dict(zip(names, states)))
            expect = Request.ON if "on" in states else Request.OFF
            self.assertIs(got, expect)
            counts[got] += 1
        self.assertEqual(counts, {Request.ON: 4**8 - 3**8, Request.OFF: 3**8})

    def test_each_room_loss_and_return_drops_old_request(self):
        for name in ZONE_IDS:
            for state, expected in (("on", Request.ON), ("unavailable", Request.OFF),
                                    ("unknown", Request.OFF), ("off", Request.OFF),
                                    ("on", Request.ON)):
                self.assertIs(native_room_request({name: state}), expected)

    def test_other_zone_survives_loss(self):
        a, b = sorted(ZONE_IDS)[:2]
        sample = {a: "on", b: "on"}
        self.assertIs(native_room_request(sample), Request.ON)
        sample[a] = "unavailable"
        self.assertIs(native_room_request(sample), Request.ON)
        sample[b] = "off"
        self.assertIs(native_room_request(sample), Request.OFF)

    def test_no_boiler_input(self):
        self.assertIs(native_room_request({}), Request.OFF)
        for key in ("sensor.boiler_servicecodenumber", "binary_sensor.boiler_burngas",
                    "sensor.system_bus_status", "switch.kotel_rele_spinac", "other"):
            with self.assertRaises(ValueError):
                native_room_request({key: "on"})


class NonActuatingFixture(unittest.TestCase):
    def test_only_room_flags_and_no_service_calls(self):
        import pathlib
        import yaml
        src = pathlib.Path(__file__).parent / "fixtures" / "thermostat_single_owner_intent.yaml"
        rule, = yaml.safe_load(src.read_text(encoding="utf-8"))
        self.assertIs(rule["initial_state"], False)
        ids = {"binary_sensor." + z + "_potrebne_teplo" for z in ZONE_IDS}
        self.assertEqual(set(rule["triggers"][0]["entity_id"]), ids)
        decision, = rule["actions"]
        branch, = decision["choose"]
        cond, = branch["conditions"]
        self.assertEqual(cond["condition"], "or")
        self.assertEqual(set(c["entity_id"] for c in cond["conditions"]), ids)
        for c in cond["conditions"]:
            self.assertEqual(c, dict(condition="state", entity_id=c["entity_id"], state="on"))
        for seq, val in ((branch["sequence"], "on"), (decision["default"], "off")):
            self.assertEqual(seq, [{"event": "thermostat_shadow_room_request",
                                    "event_data": {"demand": val}}])
