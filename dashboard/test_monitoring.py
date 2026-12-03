import unittest
from time import monotonic, sleep

from fastapi import HTTPException

from monitoring_service import DemoRobot, ModeRequest, Monitoring


class FixtureRobot(DemoRobot):
    def __init__(self):
        self.mode = "patrol"
        self.is_still = False
        self.ready = False
        self.events = []

    def runstop(self, engaged):
        self.events.append(("runstop", engaged))

    def source(self):
        return self.mode

    def stationary(self):
        return self.is_still

    def cancel_motion(self, source):
        self.events.append(("cancel", source))

    def stop_source(self, source):
        self.events.append(("stop", source))
        self.mode = None

    def start_source(self, mode, map_name):
        self.events.append(("start", mode))
        self.mode = mode

    def check_ready(self, mode, map_name):
        if not self.ready:
            raise RuntimeError("Destination service is not ready.")


class MonitoringTest(unittest.TestCase):
    def setUp(self):
        self.robot = FixtureRobot()
        self.monitor = Monitoring(self.robot, initial_mode="patrol")

    def wait_for(self, predicate):
        deadline = monotonic() + 3
        while monotonic() < deadline:
            if predicate():
                return
            sleep(0.01)
        self.fail(self.monitor.snapshot())

    def test_handoff_waits_for_stop_then_requires_ready_confirmation(self):
        request = ModeRequest(mode="teleoperate")
        self.monitor.switch(request)
        self.wait_for(lambda: ("cancel", "patrol") in self.robot.events)
        self.assertEqual(self.robot.events, [("runstop", True), ("cancel", "patrol")])
        with self.assertRaises(HTTPException):
            self.monitor.switch(request)

        self.robot.is_still = True
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "waiting")
        self.assertEqual(self.robot.events[:5], [
            ("runstop", True), ("cancel", "patrol"), ("stop", "patrol"),
            ("start", "teleoperate"), ("runstop", True),
        ])
        with self.assertRaises(HTTPException):
            self.monitor.enable()
        self.assertNotIn(("runstop", False), self.robot.events)
        self.robot.ready = True
        self.assertEqual(self.monitor.enable()["phase"], "ready")
        self.assertEqual(self.robot.events[-1], ("runstop", False))

    def test_stop_during_wind_down_keeps_target_off(self):
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.wait_for(lambda: ("cancel", "patrol") in self.robot.events)
        self.assertTrue(self.monitor.stop()["stopped"])
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "fault")
        self.assertNotIn(("start", "teleoperate"), self.robot.events)
        self.assertNotIn(("runstop", False), self.robot.events)


if __name__ == "__main__":
    unittest.main()
