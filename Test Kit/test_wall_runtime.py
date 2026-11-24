"""Exercise the real wall-control loop with a fake ROS transport and clock."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import patch

from test_wall_logic import wall_scan


class WallRuntimeTests(unittest.TestCase):
    def run_case(self, execute=False, obstacle=False, competitor=False):
        spec = importlib.util.spec_from_file_location(
            "wall_test_runtime", Path(__file__).with_name("04_approach_wall_ros.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        elapsed, callbacks, published, publishers = [0.0], {}, [], []

        class Twist:
            def __init__(self):
                self.linear = NS(x=0.0, y=0.0, z=0.0)
                self.angular = NS(x=0.0, y=0.0, z=0.0)

        class Node:
            def __init__(self, *args):
                pass

            def create_subscription(self, kind, topic, callback, qos):
                callbacks[topic] = callback

            def create_publisher(self, *args):
                publishers.append(True)
                return NS(publish=lambda m: published.append(m.linear.x))

            def get_clock(self):
                return NS(now=lambda: NS(nanoseconds=int((100.0 + elapsed[0]) * 1e9)))

            def count_publishers(self, topic):
                return 2 if competitor else 1

            def count_subscribers(self, topic):
                return 1

            def destroy_node(self):
                pass

        def header():
            value = 100.0 + elapsed[0]
            seconds = int(value)
            return NS(stamp=NS(sec=seconds, nanosec=int((value - seconds) * 1e9)),
                      frame_id="base_footprint")

        def spin_once(*args, **kwargs):
            elapsed[0] += 0.1
            # Simulate the scan pipeline dropping out after two healthy frames.
            if elapsed[0] < 0.25 or not execute:
                callbacks["/scan_filtered"](NS(
                    header=header(), ranges=wall_scan(0.70 if obstacle else 1.2),
                    angle_min=-1.5707963267948966, angle_increment=0.017453292519943295,
                    range_min=0.05, range_max=100.0))
            callbacks["/wheel_odom"](NS(
                header=header(), child_frame_id="base_footprint",
                pose=NS(pose=NS(position=NS(x=0.0, y=0.0)))))
            for topic, value in (("/is_homed", True), ("/is_runstopped", False),
                                 ("/mode", "navigation")):
                callbacks[topic](NS(data=value))

        fake_modules = {
            "rclpy": NS(init=lambda **k: None, ok=lambda: True,
                         spin_once=spin_once, shutdown=lambda: None),
            "rclpy.node": NS(Node=Node),
            "rclpy.qos": NS(QoSProfile=lambda **k: None,
                            DurabilityPolicy=NS(TRANSIENT_LOCAL=1), qos_profile_sensor_data=None),
            "rclpy.signals": NS(SignalHandlerOptions=NS(NO=0)),
            "geometry_msgs.msg": NS(Twist=Twist),
            "nav_msgs.msg": NS(Odometry=object),
            "sensor_msgs.msg": NS(LaserScan=object),
            "std_msgs.msg": NS(Bool=object, String=object),
        }
        argv = ["wall", "--front-extent", "0.3", "--half-width", "0.3"]
        if execute:
            argv.append("--execute")
        with patch.dict(sys.modules, fake_modules), patch.object(sys, "argv", argv), \
                patch.object(script.time, "monotonic", side_effect=lambda: 10.0 + elapsed[0]), \
                patch.object(script.time, "sleep"), patch("builtins.print"):
            code = script.main()
        return code, published, publishers

    def test_monitor_never_creates_command_publisher(self):
        code, speeds, publishers = self.run_case()
        self.assertEqual(code, 0)
        self.assertEqual(speeds, [])
        self.assertEqual(publishers, [])

    def test_stale_scan_stops_after_healthy_forward_motion(self):
        code, speeds, _ = self.run_case(execute=True)
        self.assertEqual(code, 1)
        self.assertIn(0.05, speeds)
        self.assertEqual(speeds[-3:], [0.0, 0.0, 0.0])
        first_stop = speeds.index(0.0)
        self.assertTrue(all(speed == 0.0 for speed in speeds[first_stop:]))

    def test_close_wall_never_allows_forward_command(self):
        code, speeds, _ = self.run_case(execute=True, obstacle=True)
        self.assertEqual(code, 0)
        self.assertTrue(speeds)
        self.assertTrue(all(speed == 0.0 for speed in speeds))

    def test_competing_publisher_never_allows_forward_command(self):
        code, speeds, _ = self.run_case(execute=True, competitor=True)
        self.assertEqual(code, 1)
        self.assertTrue(all(speed == 0.0 for speed in speeds))


if __name__ == "__main__":
    unittest.main()
