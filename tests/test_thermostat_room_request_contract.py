"""Pure room-demand aggregation, not relay authorization or a deployable controller."""
import itertools
import unittest

def room_request(zones):
    """Eight explicit native heat-needed reports; unknown is not a request.

    Return None if no affirmative request and at least one report is unknown.
    No boiler telemetry, PI average, auxiliary target or actuator is involved.
    """
    if len(zones) != 8 or any(x is not True and x is not False and x is not None for x in zones):
        raise ValueError("expected eight tri-state room reports")
    if any(x is True for x in zones):
        return True
    if any(x is None for x in zones):
        return None
    return False

class RoomRequestContract(unittest.TestCase):
    def test_all_binary_combinations(self):
        for zones in itertools.product((False, True), repeat=8):
            self.assertIs(room_request(zones), any(zones))

    def test_all_tristate_combinations(self):
        for zones in itertools.product((False, True, None), repeat=8):
            expected = True if True in zones else None if None in zones else False
            self.assertIs(room_request(zones), expected)

    def test_each_single_room(self):
        for index in range(8):
            zones = [False] * 8
            zones[index] = True
            self.assertIs(room_request(zones), True)

    def test_invalid_reports(self):
        for zones in ([], [False]*7, [False]*9, [False]*7+["on"]):
            with self.assertRaises(ValueError):
                room_request(zones)
