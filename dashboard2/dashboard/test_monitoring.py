import unittest
from threading import Event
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

    def test_switch_shuts_down_stationary_navigation_after_stale_cancellation(self):
        self.robot.is_still = True

        def stale_cancel(_source):
            raise RuntimeError("Nav2 cancellation was not confirmed")

        self.robot.cancel_motion = stale_cancel
        with self.assertLogs("monitoring_service", "WARNING"):
            self.monitor.switch(ModeRequest(mode="teleoperate"))
            self.wait_for(lambda: self.monitor.snapshot()["phase"] == "waiting")
        self.assertLess(self.robot.events.index(("stop", "patrol")),
                        self.robot.events.index(("start", "teleoperate")))
        self.assertTrue(self.monitor.snapshot()["stopped"])

    def test_reset_overrides_in_flight_start_and_leaves_both_modes_off(self):
        self.robot.is_still = True
        entered, finish = Event(), Event()
        original = self.robot.start_source

        def pending_start(mode, name):
            entered.set()
            finish.wait(3)
            original(mode, name)

        self.robot.start_source = pending_start
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.assertTrue(entered.wait(3))
        try:
            self.assertEqual(self.monitor.reset()["phase"], "resetting")
            with self.assertRaises(HTTPException):
                self.monitor.switch(ModeRequest(mode="patrol"))
        finally:
            finish.set()
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "idle")
        self.assertIsNone(self.robot.mode)
        self.assertIsNone(self.monitor.snapshot()["mode"])
        self.assertTrue(self.monitor.snapshot()["stopped"])
        self.assertNotIn(("runstop", False), self.robot.events)

    def test_physical_runstop_brings_back_enable_controls(self):
        self.robot.ready = True
        self.monitor.observe_runstop()
        self.assertEqual(self.monitor.snapshot()["phase"], "waiting")
        self.assertTrue(self.monitor.snapshot()["stopped"])
        self.assertEqual(self.monitor.enable()["phase"], "ready")
        self.assertFalse(self.monitor.snapshot()["stopped"])


if __name__ == "__main__":
    unittest.main()
