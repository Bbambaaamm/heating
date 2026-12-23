"""Non-actuating conceptual comparison; not a controller or deployment fixture."""
import unittest

def compare(*, demand, ww, relay, fault=False, hot=False, telemetry=True, recovery=False):
    """Report differences in intent, never a command or permission to ignite."""
    safety_review = fault or hot or not telemetry or recovery
    return {
        "thermostat_demand": demand,
        "existing_ww_interruption": relay and ww is True,
        "ww_context_requires_review": ww is not False,
        "independent_safety_required": safety_review,
        "physical_flow_verified": False,
        "deployment_allowed": False,
    }

class ThermostatShadowTests(unittest.TestCase):
    def test_ww_interrupts_existing_request(self):
        r=compare(demand=True,ww=True,relay=True)
        self.assertTrue(r["existing_ww_interruption"])
        self.assertTrue(r["thermostat_demand"])
        self.assertFalse(r["deployment_allowed"])
    def test_no_demand(self):
        self.assertFalse(compare(demand=False,ww=False,relay=False)["thermostat_demand"])
    def test_independent_safety(self):
        for flags in ({"fault":True},{"hot":True},{"telemetry":False},{"recovery":True}):
            with self.subTest(flags=flags):
                r=compare(demand=True,ww=True,relay=True,**flags)
                self.assertTrue(r["independent_safety_required"])
                self.assertFalse(r["deployment_allowed"])
    def test_unknown_ww(self):
        self.assertTrue(compare(demand=True,ww=None,relay=False)["ww_context_requires_review"])
    def test_no_physical_flow_claim(self):
        self.assertFalse(compare(demand=True,ww=False,relay=True)["physical_flow_verified"])
