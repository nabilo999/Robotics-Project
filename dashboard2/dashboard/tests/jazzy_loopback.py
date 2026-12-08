"""Run real Nav2 against a kinematic base and synthetic LiDAR in an isolated ROS domain."""

import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import rclpy
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import TransformStamped, Twist
from nav_msgs.msg import OccupancyGrid, Odometry, Path as RosPath
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import LaserScan
from std_msgs.msg import Bool, String
from tf2_ros import TransformBroadcaster, StaticTransformBroadcaster
import yaml

from stretch4_nav_webapp.automation import Automation
from stretch4_nav_webapp.automation_ros import RosAutomation
from stretch4_nav_webapp.clearance import Clearance


class KinematicBase(Node):
    def __init__(self, slam=False):
        super().__init__("dashboard_test_base")
        self.slam = slam
        latch = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.map_pub = self.create_publisher(OccupancyGrid, "/map", latch)
        self.mode_pub = self.create_publisher(String, "/mode", latch)
        self.stop_pub = self.create_publisher(Bool, "/is_runstopped", latch)
        self.odom = self.create_publisher(Odometry, "/wheel_odom", 10)
        self.scan = self.create_publisher(LaserScan, "/scan_filtered", qos_profile_sensor_data)
        self.create_subscription(Twist, "/cmd_vel", self.velocity, 10)
        self.create_subscription(RosPath, "/plan", self.on_plan, 10)
        self.create_subscription(OccupancyGrid, "/global_costmap/costmap", self.on_costmap, latch)
        self.create_subscription(OccupancyGrid, "/local_costmap/costmap", self.on_local_costmap, latch)
        self.tf = TransformBroadcaster(self)
        self.static_tf = StaticTransformBroadcaster(self)
        self.x, self.y, self.yaw = 0.0, 0.0, 0.0
        self.v, self.w, self.command_at = 0.0, 0.0, 0.0
        self.odom_speed = 0.0
        self.freeze = False
        self.dynamic = None
        self.plans = []
        self.costmap = None
        self.local_costmap = None
        self.static = (1.5, -0.4, 2.15, 0.4)
        self.unexplored_from_x = math.inf
        self.create_timer(0.05, self.step)
        self.create_timer(0.16, self.laser)
        self.create_timer(0.5, self.publish_map)
        self.static_tf.sendTransform(self.transform("base_link", "laser"))

    def velocity(self, msg):
        self.v, self.w = msg.linear.x, msg.angular.z
        self.command_at = time.monotonic()

    def on_plan(self, msg):
        self.plans = (self.plans + [[(p.pose.position.x, p.pose.position.y) for p in msg.poses]])[-120:]

    def on_costmap(self, msg):
        self.costmap = msg

    def on_local_costmap(self, msg):
        self.local_costmap = msg

    def transform(self, parent, child, x=0.0, y=0.0, yaw=0.0):
        msg = TransformStamped()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.header.frame_id, msg.child_frame_id = parent, child
        msg.transform.translation.x, msg.transform.translation.y = x, y
        msg.transform.rotation.z, msg.transform.rotation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        return msg

    def step(self):
        fresh = time.monotonic() - self.command_at < 0.5
        v = self.v if fresh and not self.freeze else 0.0
        self.odom_speed = v
        w = self.w if fresh else 0.0
        self.x += 0.05 * v * math.cos(self.yaw)
        self.y += 0.05 * v * math.sin(self.yaw)
        self.yaw += 0.05 * w
        transforms = [self.transform("odom", "base_link", self.x, self.y, self.yaw)]
        if not self.slam:
            transforms.insert(0, self.transform("map", "odom"))
        self.tf.sendTransform(transforms)
        odom = Odometry()
        odom.header.frame_id, odom.child_frame_id = "odom", "base_link"
        odom.header.stamp = self.get_clock().now().to_msg()
        odom.pose.pose.position.x, odom.pose.pose.position.y = self.x, self.y
        odom.pose.pose.orientation.z = math.sin(self.yaw / 2)
        odom.pose.pose.orientation.w = math.cos(self.yaw / 2)
        odom.twist.twist.linear.x, odom.twist.twist.angular.z = v, w
        self.odom.publish(odom)

    def publish_map(self):
        self.mode_pub.publish(String(data="navigation"))
        self.stop_pub.publish(Bool(data=False))
        if self.slam:
            return
        msg = OccupancyGrid()
        msg.header.frame_id = "map"
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.info.resolution = 0.05
        msg.info.width, msg.info.height = 140, 80
        msg.info.origin.position.x, msg.info.origin.position.y = -2.0, -2.0
        msg.info.origin.orientation.w = 1.0
        msg.data = [100 if row in {0, 79} or col in {0, 139}
                    or inside((col * 0.05 - 1.975, row * 0.05 - 1.975), self.static)
                    else (-1 if col * 0.05 - 1.975 > self.unexplored_from_x else 0)
                    for row in range(80) for col in range(140)]
        self.map_pub.publish(msg)

    def laser(self):
        msg = LaserScan()
        msg.header.frame_id = "laser"
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.angle_min, msg.angle_max = -math.pi, math.pi
        msg.angle_increment = math.pi / 180
        msg.range_min, msg.range_max = 0.03, 6.0
        obstacles = [self.static, (4.95, -2, 5, 2), (-2, -2, -1.95, 2), (-2, 1.95, 5, 2), (-2, -2, 5, -1.95)]
        if self.dynamic:
            obstacles.append(self.dynamic)
        msg.ranges = [min(5.99, *(ray(self.x, self.y, self.yaw + i * math.pi / 180, rect)
                                  for rect in obstacles)) for i in range(-180, 181)]
        self.scan.publish(msg)

    def cell(self, x, y, local=False):
        grid = self.local_costmap if local else self.costmap
        if grid is None:
            return -1
        i = math.floor((x - grid.info.origin.position.x) / grid.info.resolution)
        j = math.floor((y - grid.info.origin.position.y) / grid.info.resolution)
        if not (0 <= i < grid.info.width and 0 <= j < grid.info.height):
            return -1
        return grid.data[j * grid.info.width + i]


def inside(point, rect):
    return rect[0] <= point[0] <= rect[2] and rect[1] <= point[1] <= rect[3]


def ray(x, y, yaw, rectangle):
    c, s = math.cos(yaw), math.sin(yaw)
    c = c if abs(c) > 1e-7 else 1e-7
    s = s if abs(s) > 1e-7 else 1e-7
    ax, bx = sorted(((rectangle[0] - x) / c, (rectangle[2] - x) / c))
    ay, by = sorted(((rectangle[1] - y) / s, (rectangle[3] - y) / s))
    near, far = max(ax, ay, 0.03), min(bx, by)
    return near if near <= far else math.inf


def until(ok, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = ok()
        if value:
            return value
        time.sleep(0.10)
    raise AssertionError("Condition did not become true within " + str(timeout) + " seconds.")


def nav_params(path):
    share = Path(get_package_share_directory("nav2_bringup"))
    params = yaml.safe_load((share / "params/nav2_params.yaml").read_text())
    for section in ("controller_server", "bt_navigator", "velocity_smoother"):
        params[section]["ros__parameters"]["odom_topic"] = "/wheel_odom"
    for section in ("controller_server", "behavior_server", "velocity_smoother", "collision_monitor"):
        params[section]["ros__parameters"]["enable_stamped_cmd_vel"] = False
    for name, source in (("global_costmap", "obstacle_layer"), ("local_costmap", "voxel_layer")):
        costmap = params[name][name]["ros__parameters"]
        costmap.update(robot_base_frame="base_link", always_send_full_costmap=True)
        costmap[source]["scan"].update(topic="/scan_filtered", marking=True, clearing=True, inf_is_valid=True)
    params["collision_monitor"]["ros__parameters"]["scan"]["topic"] = "/scan_filtered"
    params["collision_monitor"]["ros__parameters"]["base_frame_id"] = "base_link"
    params["controller_server"]["ros__parameters"]["progress_checker"]["movement_time_allowance"] = 6.0
    path.write_text(yaml.safe_dump(params))


def run_trials(base, robot, automation, gamepad_running):
    def go(label, x, y, yaw=0):
        state = automation.start_navigation("single", "fixture", [{"x": x, "y": y, "yaw": yaw}])
        assert state["goal"]["id"]
        print("SUBMITTED", label, state["goal"]["id"], flush=True)

    def finish(label, expected, timeout=45):
        until(lambda: automation.status()["state"] != "driving", timeout)
        state = automation.status()
        print(label, json.dumps({"state": state["state"], "goal": state["goal"]}), flush=True)
        assert state["state"] == expected, state
        assert state["goal"]["stop_confirmed"], state
        return state

    def stall():
        base.freeze = True
        start = (base.x, base.y, base.yaw)
        go("turn-without-translation", base.x, base.y + 1.0, math.pi / 2)
        stalled = finish("turn-without-translation", "failed")
        assert math.dist((base.x, base.y), start[:2]) < 0.05
        assert abs(math.remainder(base.yaw - start[2], math.tau)) > 0.25
        assert stalled["goal"]["status"] in {5, 6}
        base.freeze = False

    if os.environ.get("JAZZY_STALL_ONLY") == "1":
        stall()
        return

    if os.environ.get("JAZZY_CLEARANCE_ONLY") == "1":
        robot.clearance = Clearance(enabled=True, person_m=0.65, robot_m=0.30)
        until(lambda: robot.issue("navigation") is None, 12)
        go("custom-clearance", 1.1, 0.0)
        assert robot.inflation_applied[0] == 0.65
        assert set(robot.inflation_original) == {"local_costmap", "global_costmap"}
        until(lambda: base.x > 0.14, 8)
        base.dynamic = (1.02, -0.24, 1.15, 0.24)
        result = finish("custom-clearance", "failed")
        assert "Requested gap 0.65 m" in result["reason"]
        assert base.x < 0.45
        base.dynamic = None
        robot.clearance = Clearance()
        go("stock-clearance-restored", 0.85, 0.0)
        assert robot.inflation_applied == (None, None)
        finish("stock-clearance-restored", "completed")
        return

    go("straight", 0.9, 0.0)
    finish("straight", "completed")
    go("turn-then-drive", 0.75, -0.9, -math.pi / 2)
    finish("turn-then-drive", "completed")
    go("around-static-obstacle", 2.8, 0.1)
    finish("around-static-obstacle", "completed")
    assert any(any(x > 1.5 and x < 2.15 and abs(y) > 0.4 for x, y in plan) for plan in base.plans)

    go("dynamic-alternate", 4.25, 0.1)
    until(lambda: base.x > 2.75, 6)
    base.dynamic = (3.45, -0.35, 3.65, 0.48)
    until(lambda: all(base.cell(3.47, 0.1, local) >= 90 for local in (False, True)), 15)
    finish("dynamic-alternate", "completed")
    assert any(any(3.4 < x < 3.8 and (y < -0.45 or y > 0.55) for x, y in plan) for plan in base.plans)
    base.dynamic = None
    until(lambda: all(0 <= base.cell(3.47, 0.1, local) < 90 for local in (False, True)), 15)
    print("dynamic obstacle marked, alternate path followed, cell cleared", flush=True)

    go("cancel", 2.65, -1.15)
    time.sleep(0.9)
    automation.cancel()
    finish("cancel", "cancelled")

    stall()

    base.dynamic = (base.x - 1.0, 1.2, base.x + 0.7, 1.9)
    until(lambda: base.cell(base.x, 1.25) >= 90, 10)
    go("blocked-destination", base.x, 1.5)
    finish("blocked-destination", "failed")
    base.dynamic = None
    automation.start_navigation("route", "fixture", [
        {"name": "First stop", "x": 3.45, "y": -0.65, "yaw": 0.0},
        {"name": "Second stop", "x": 3.0, "y": -1.0, "yaw": 0.0},
    ])
    route = finish("two-stop-route", "completed")
    assert [result["target"]["name"] for result in route["results"]] == ["First stop", "Second stop"]
    assert all(result["stop_confirmed"] for result in route["results"])

    go("gamepad-conflict", 2.5, -1.15)
    until(lambda: math.hypot(base.odom_speed, base.w) > 0.03, 8)
    gamepad_running.set()
    conflict = finish("gamepad-conflict", "failed")
    assert "Gamepad teleoperation is running" in conflict["reason"]


def main():
    rclpy.init()
    base = KinematicBase()
    base_thread = threading.Thread(target=rclpy.spin, args=(base,), daemon=True)
    base_thread.start()
    gamepad_running = threading.Event()
    robot = RosAutomation({}, lambda: "navigation", lambda: True, gamepad_active=gamepad_running.is_set)
    robot.start()
    automation = Automation(robot, lambda name: {}, lambda: None)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "params.yaml"
        nav_params(path)
        log_path = Path(os.environ.get("JAZZY_LOOPBACK_LOG", "/tmp/dashboard-nav2-loopback.log"))
        with log_path.open("w+") as nav_log:
            process = subprocess.Popen(["ros2", "launch", "nav2_bringup", "navigation_launch.py",
                                        f"params_file:={path}", "use_composition:=False"],
                                       stdout=nav_log, stderr=subprocess.STDOUT)
            try:
                until(lambda: robot.issue("navigation") is None, 40)
                run_trials(base, robot, automation, gamepad_running)
            except Exception:
                nav_log.seek(0)
                print(nav_log.read()[-8000:], flush=True)
                print("LAST READINESS:", robot.issue("navigation"), flush=True)
                raise
            finally:
                nav_log.seek(0)
                for line in nav_log:
                    if any(token in line.lower() for token in ("failed to make progress", "no valid path", "goal occupied")):
                        print(line.rstrip(), flush=True)
                automation.closed.set()
                if automation.worker:
                    automation.worker.join(6)
                robot.close()
                process.terminate()
                process.wait(timeout=20)
                rclpy.shutdown()
                base_thread.join(timeout=2)
                base.destroy_node()


if __name__ == "__main__":
    main()
