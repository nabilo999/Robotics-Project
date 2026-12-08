import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from time import monotonic, sleep

from fastapi import HTTPException

from monitoring_service import DemoRobot, ModeRequest, Monitoring
from robot_lifecycle import TELEOP_UNIT, TeleopService, motion_processes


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

    def test_stop_navigation_releases_patrol_without_starting_another_mode(self):
        self.robot.is_still = True
        self.assertEqual(self.monitor.stop_navigation(), {"ok": True, "stopped": True})
        self.assertEqual(self.robot.events, [("runstop", True), ("cancel", "patrol"), ("stop", "patrol")])
        self.assertEqual(self.monitor.snapshot()["phase"], "idle")
        self.assertIsNone(self.monitor.snapshot()["mode"])

    def test_stop_during_wind_down_keeps_target_off(self):
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.wait_for(lambda: ("cancel", "patrol") in self.robot.events)
        self.assertTrue(self.monitor.stop()["stopped"])
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "fault")
        self.assertNotIn(("start", "teleoperate"), self.robot.events)
        self.assertNotIn(("runstop", False), self.robot.events)


    def test_both_handoff_directions_check_exit_and_target_start(self):
        self.robot.is_still = True

        def exited():
            self.assertIsNone(self.robot.mode)
            self.robot.events.append(("exited", None))

        def ready(mode, check_interrupted):
            check_interrupted()
            self.robot.events.append(("started", mode))

        self.robot.wait_for_driver_exit = exited
        self.robot.wait_for_start = ready
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "waiting")
        self.monitor.switch(ModeRequest(mode="patrol", map_name="office"))
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "waiting")
        for mode in ("teleoperate", "patrol"):
            start = self.robot.events.index(("start", mode))
            self.assertEqual(self.robot.events[start - 1], ("exited", None))
            self.assertEqual(self.robot.events[start + 1:start + 3],
                             [("runstop", True), ("started", mode)])

    def test_external_motion_blocks_start(self):
        self.robot.is_still = True
        self.robot.mode = None

        def conflict():
            raise RuntimeError("External stretch_gamepad_teleop (PID 123)")

        self.robot.wait_for_driver_exit = conflict
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "fault")
        self.assertEqual(self.robot.events, [("runstop", True)])
        self.assertIn("PID 123", self.monitor.snapshot()["detail"])

    def test_target_start_failure_cleans_only_target_with_runstop_latched(self):
        self.robot.mode = None

        def fail(mode, map_name):
            self.robot.events.append(("start", mode))
            raise RuntimeError("See journal")

        self.robot.start_source = fail
        self.robot.cleanup_failed_start = lambda mode: self.robot.events.append(("cleanup", mode))
        self.monitor.switch(ModeRequest(mode="teleoperate"))
        self.wait_for(lambda: self.monitor.snapshot()["phase"] == "fault")
        self.assertEqual(self.robot.events, [
            ("runstop", True), ("start", "teleoperate"), ("runstop", True), ("cleanup", "teleoperate"),
        ])
        self.assertTrue(self.monitor.snapshot()["stopped"])

    def test_patrol_repeats_after_explicit_start_and_stops_dispatch(self):
        visited = []
        self.robot.patrol_route = lambda name: [{"name": "A"}, {"name": "B"}]
        self.robot.check_patrol_entry = lambda: None

        def leg(location, stopped):
            visited.append(location["name"])
            stopped.wait(0.1)

        self.robot.patrol_leg = leg
        self.assertEqual(visited, [])
        self.monitor.start_patrol()
        self.wait_for(lambda: len(visited) >= 3)
        self.monitor.stop()
        self.wait_for(lambda: not self.monitor.snapshot()["route_active"])
        self.assertEqual(visited[:3], ["A", "B", "A"])
        self.assertIsNone(self.monitor.snapshot()["destination"])
        self.assertTrue(self.monitor.snapshot()["stopped"])

    def test_patrol_failure_latches_runstop(self):
        self.robot.patrol_route = lambda name: [{"name": "A"}, {"name": "B"}]
        self.robot.check_patrol_entry = lambda: None

        def leg(location, stopped):
            raise RuntimeError("Lost localization")

        self.robot.patrol_leg = leg
        self.monitor.start_patrol()
        self.wait_for(lambda: not self.monitor.snapshot()["route_active"])
        self.assertEqual(self.robot.events, [("runstop", True)])
        self.assertIn("Lost localization", self.monitor.snapshot()["detail"])


class TeleopServiceTest(unittest.TestCase):
    def test_service_only_stops_owned_instance(self):
        teleop = TeleopService()
        with patch.object(teleop, "_systemctl") as systemctl:
            teleop.stop()
            systemctl.assert_not_called()
        with patch.object(teleop, "state", return_value="active"):
            with self.assertRaisesRegex(RuntimeError, "running outside"):
                teleop.assert_inactive()

    def test_failed_start_can_be_stopped_and_ownership_is_cleared(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, XDG_RUNTIME_DIR=directory):
            teleop = TeleopService()
            with (patch.object(teleop, "validate"),
                  patch.object(teleop, "state", return_value="inactive"),
                  patch("robot_lifecycle.require_free_ports"),
                  patch.object(teleop, "_systemctl", side_effect=[RuntimeError("startup failed"), ""]) as calls):
                with self.assertRaisesRegex(RuntimeError, "startup failed"):
                    teleop.start()
                self.assertTrue(teleop.owner_file.exists())
                teleop.stop()
                self.assertFalse(teleop.owner_file.exists())
                self.assertFalse(teleop.owned)
                calls.assert_called_with("stop", timeout=40)

    def test_port_conflict_does_not_claim_service(self):
        teleop = TeleopService()
        with (patch.object(teleop, "validate"),
              patch.object(teleop, "state", return_value="inactive"),
              patch("robot_lifecycle.listening", side_effect=lambda port: port == 9090),
              patch.object(teleop, "_systemctl") as calls):
            with self.assertRaisesRegex(RuntimeError, "9090"):
                teleop.start()
            calls.assert_not_called()
        self.assertFalse(teleop.owned)

    def test_motion_detection_identifies_gamepad_but_not_body_server(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for pid, command in (("123", "stretch_gamepad_teleop"), ("456", "stretch_body_server")):
                proc = root / pid
                proc.mkdir()
                (proc / "cmdline").write_bytes(f"/usr/bin/python3\0/home/robot/.local/bin/{command}\0".encode())
            self.assertEqual(motion_processes(root), ["stretch_gamepad_teleop (PID 123)"])

    def test_setup_is_repeatable_and_installs_only_dashboard_service(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "setup.bash").touch()
            (root / "server.js").touch()
            systemctl = root / "systemctl"
            systemctl.write_text('#!/bin/bash\nif [[ "$2" == show ]]; then echo inactive; fi\n')
            systemctl.chmod(0o755)
            env = {**os.environ, "PATH": f"{root}:{os.environ['PATH']}", "XDG_CONFIG_HOME": directory,
                   "STRETCH_ROS_SETUP": str(root / "setup.bash"), "STRETCH_WEB_TELEOP": directory}
            command = ["bash", str(Path(__file__).with_name("setup-teleop-service.sh"))]
            for _ in range(2):
                subprocess.run(command, env=env, check=True, capture_output=True)
            units = list((root / "systemd/user").iterdir())
            self.assertEqual([unit.name for unit in units], [TELEOP_UNIT])
            content = units[0].read_text()
            for setting in ("Type=notify", "KillMode=control-group", "Restart=no", "start-managed-teleop.sh"):
                self.assertIn(setting, content)


if __name__ == "__main__":
    unittest.main()
