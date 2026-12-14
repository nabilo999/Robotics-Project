"""Jazzy adapter for Nav2 actions, fresh robot state and the Auto Map command lease."""

import math
from collections import deque
import threading
import time

from .automation import ActionRejected, MotionUnconfirmed, action_result
from .clearance import Clearance, guard_reason, inflation_for, nearest_return
from .exploration import allowed, frontiers
from .patrol_mapping import yaw
from .perception import rotate_translate


def wait_for(future, seconds):
    deadline = time.monotonic() + seconds
    while not future.done() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not future.done():
        raise TimeoutError("ROS operation timed out.")
    return future.result()


class NavGoal:
    def __init__(self, handle, odometry, diagnostics=lambda: [], transforms=lambda: {}, stop_controller=lambda: None):
        self.id = bytes(handle.goal_id.uuid).hex()
        self.handle = handle
        self.odometry = odometry
        self.diagnostics = diagnostics
        self.transforms = transforms
        self.stop_controller = stop_controller
        self.failed = False
        self.future = handle.get_result_async()

    def result(self):
        return self._result(self.future.result()) if self.future.done() else None

    def _result(self, response):
        result = action_result(response)
        self.failed = result["state"] != "reached"
        if self.failed:
            result["nav2_logs"] = self.diagnostics()
            if result["error_code"] == 102:
                result["transforms"] = self.transforms()
        return result

    def cancel(self):
        if not self.future.done():
            self.handle.cancel_goal_async()
        response = self._result(wait_for(self.future, 3.0))
        if response["state"] not in {"reached", "aborted", "cancelled"}:
            raise RuntimeError("No terminal action status.")
        self.confirm_stop()
        return {**response, "stop_confirmed": True}

    def confirm_stop(self):
        if self.failed:
            self.stop_controller()
        confirm_stationary(self.odometry)


def confirm_stationary(odometry):
    started = time.monotonic()
    deadline = started + 2
    stopped_since = None
    while time.monotonic() < deadline:
        now = time.monotonic()
        stamp, speed, yaw_rate = odometry()
        if stamp >= started and now - stamp < 0.5 and speed < 0.015 and abs(yaw_rate) < 0.03:
            stopped_since = now if stopped_since is None else stopped_since
            if now - stopped_since >= 0.25:
                return
        else:
            stopped_since = None
        time.sleep(0.05)
    raise RuntimeError("Odometry did not confirm a stationary robot.")


class RosAutomation:
    def __init__(self, config, active_mode, connected, stack_key=None, gamepad_active=None):
        self.config = config
        self.active_mode = active_mode
        self.connected = connected
        self.stack_key = stack_key or active_mode
        self.gamepad_active = gamepad_active
        self.gamepad_running = False
        self.gamepad_watch_stop = threading.Event()
        self.gamepad_watch = None
        self.clearance = Clearance()
        self.clearance_error = None
        self.clearance_scan = (0, None)
        self.clearance_footprint = (0, math.nan)
        self.inflation_stack = None
        self.inflation_original = {}
        self.inflation_applied = None
        self.node = None
        self.cmd = None
        self.arm_scan = None
        self.bounds = None
        self.keepouts = []
        self.lease = 0
        self.odom = (0, math.inf, math.inf)
        self.quip_odometry = None
        self.quip_path = None
        self.scan = 0
        self.latest_scan = None
        self.map = (0, None)
        self.costmaps = {}
        self.costmap_frames = {}
        self.driver_mode = None
        self.runstop = None
        self.runstop_latched = False
        self.last_twist = None
        self.pending_acceptance = None
        self.action_goals = {}
        self.controller_goals = {}
        self.lifecycles = {}
        self.lifecycle_futures = {}
        self.errors = deque(maxlen=40)

    def start(self):
        if self.node is not None:
            return
        import rclpy
        from action_msgs.msg import GoalStatusArray
        from action_msgs.srv import CancelGoal
        from geometry_msgs.msg import PolygonStamped, Twist
        from lifecycle_msgs.srv import GetState
        from nav2_msgs.action import ComputePathToPose, NavigateToPose
        from nav2_msgs.msg import CostmapFilterInfo
        from nav_msgs.msg import OccupancyGrid, Odometry, Path as NavPath
        from rcl_interfaces.msg import Log
        from rcl_interfaces.srv import GetParameters, SetParametersAtomically
        from rclpy.action import ActionClient
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
        from std_msgs.msg import Bool, String
        from std_srvs.srv import SetBool
        from tf2_ros import Buffer, TransformListener

        if not rclpy.ok():
            rclpy.init(args=None)
        self.node = rclpy.create_node("stretch_dashboard_automation")
        self.tf = Buffer()
        self.listener = TransformListener(self.tf, self.node, spin_thread=False)
        self.nav = ActionClient(self.node, NavigateToPose, "/navigate_to_pose")
        self.planner = ActionClient(self.node, ComputePathToPose, "/compute_path_to_pose")
        self.runstop_client = self.node.create_client(SetBool, "/runstop_the_robot")
        self.controller_cancel = self.node.create_client(CancelGoal, "/follow_path/_action/cancel_goal")
        self.controller_cancel_request = CancelGoal.Request
        self.lifecycle_request = GetState.Request
        self.lifecycle_clients = {name: self.node.create_client(GetState, f"/{name}/get_state")
                                  for name in ("bt_navigator", "planner_server", "controller_server")}
        self.inflation_clients = {
            name: (
                self.node.create_client(GetParameters, f"/{name}/{name}/get_parameters"),
                self.node.create_client(SetParametersAtomically, f"/{name}/{name}/set_parameters_atomically"),
            )
            for name in ("local_costmap", "global_costmap")
        }
        latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        self.node.create_subscription(LaserScan, self.config.get("scan_topic", "/scan_filtered"),
                                      self._scan, qos_profile_sensor_data)
        self.node.create_subscription(PolygonStamped, "/local_costmap/published_footprint",
                                      self._clearance_footprint, qos_profile_sensor_data)
        self.node.create_subscription(OccupancyGrid, "/map", self._map, latched)
        for name in ("local_costmap", "global_costmap"):
            self.node.create_subscription(
                OccupancyGrid, f"/{name}/costmap",
                lambda msg, key=name: self._costmap(key, msg),
                qos_profile_sensor_data,
            )
        self.mask_info = None
        self.node.create_subscription(CostmapFilterInfo, "/auto_keepout_info",
                                      lambda msg: setattr(self, "mask_info", msg), latched)
        self.node.create_subscription(NavPath, "/plan", self._quip_plan, qos_profile_sensor_data)
        self.node.create_subscription(Odometry, "/wheel_odom", self._odom, qos_profile_sensor_data)
        self.node.create_subscription(Log, "/rosout", self._nav_log, qos_profile_sensor_data)
        self.node.create_subscription(Bool, "/is_runstopped", self._runstop, latched)
        self.node.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", self._action_status, latched)
        self.node.create_subscription(GoalStatusArray, "/follow_path/_action/status", self._controller_status, latched)
        self.node.create_subscription(String, "/mode", lambda msg: setattr(self, "driver_mode", msg.data), latched)
        self.node.create_subscription(Twist, "/dashboard/auto_cmd_vel", self._twist, 1)
        # The timer stops forwarding within 0.8 s if the state machine stalls.
        # The Stretch driver's independent velocity timeout covers process exit.
        self.node.create_timer(0.05, self._gate)
        self.node.create_timer(0.5, self._poll_lifecycle)
        self.executor = SingleThreadedExecutor()
        self.executor.add_node(self.node)
        self.thread = threading.Thread(target=self.executor.spin, daemon=True)
        self.thread.start()
        if self.gamepad_active is not None:
            self.gamepad_running = self.gamepad_active()
            self.gamepad_watch = threading.Thread(
                target=self._watch_gamepad, name="stretch-gamepad-watch", daemon=True
            )
            self.gamepad_watch.start()

    def _watch_gamepad(self):
        # Keep process inspection off the ROS executor and its velocity timer.
        while not self.gamepad_watch_stop.wait(0.5):
            self.gamepad_running = self.gamepad_active()

    def close(self):
        self.disarm()
        self.disable_arm_scan()
        self.gamepad_watch_stop.set()
        if self.gamepad_watch is not None:
            self.gamepad_watch.join(timeout=2.1)
        if self.node is not None:
            self.executor.shutdown(timeout_sec=1)
            self.thread.join(1)
            self.node.destroy_node()

    def attach_auto_gate(self):
        from geometry_msgs.msg import Twist

        self.disarm()
        self.cmd = self.node.create_publisher(Twist, "/cmd_vel", 1)

    def enable_arm_scan(self, directory):
        from .arm_scan import ArmScan

        directory.mkdir(parents=True, exist_ok=True)
        self.disable_arm_scan()
        self.arm_scan = ArmScan(self.node, directory, self._valid_stamp, lambda: self.odom,
                                self._arm_clearance, self._arm_interlock)

    def disable_arm_scan(self):
        scan, self.arm_scan = self.arm_scan, None
        if scan is not None:
            scan.close()

    def _arm_clearance(self):
        scan = self.latest_scan
        if scan is None or not self._valid_stamp(scan.header, 0.7):
            return None
        transform = self._base_transform(scan.header, use_stamp=True)
        return nearest_return(scan, transform) if transform is not None else None

    def _arm_interlock(self):
        if self.action_goals or self.controller_goals:
            return "Waiting for Nav2 to release the base before moving the arm."
        return self.issue("auto")

    def release_auto_gate(self):
        self.disarm()
        pub, self.cmd = self.cmd, None
        if pub is not None:
            self.node.destroy_publisher(pub)

    def _valid_stamp(self, header, seconds):
        from rclpy.time import Time

        age = self.node.get_clock().now() - Time.from_msg(header.stamp)
        return -0.7 < age.nanoseconds / 1e9 < seconds

    def _scan(self, msg):
        if self._valid_stamp(msg.header, 1.5) and len(msg.ranges) > 0:
            self.scan = time.monotonic()
            self.latest_scan = msg
            if self.clearance.enabled:
                transform = self._base_transform(msg.header, use_stamp=False)
                if transform is not None:
                    self.clearance_scan = self.scan, nearest_return(msg, transform)

    def patrol_sample(self, teleoperate=False):
        from rclpy.time import Time
        from tf2_ros import TransformException

        scan, (_, grid) = self.latest_scan, self.map
        if (scan is None or grid is None or (not teleoperate and self.active_mode() != "navigation") or self.runstop is not False
                or self.runstop_latched or (not teleoperate and self.gamepad_running)
                or (not teleoperate and self.driver_mode != "navigation")
                or time.monotonic() - self.odom[0] > 0.7 or not self._valid_stamp(scan.header, 1.0)):
            return None
        try:
            transform = self.tf.lookup_transform("map", scan.header.frame_id, Time.from_msg(scan.header.stamp))
        except TransformException:
            return None
        return scan, transform.transform, grid

    def _base_transform(self, header, use_stamp):
        from rclpy.time import Time
        from tf2_ros import TransformException

        try:
            time_stamp = Time.from_msg(header.stamp) if use_stamp else Time()
            return self.tf.lookup_transform("base_link", header.frame_id, time_stamp).transform
        except TransformException:
            return None

    def _clearance_footprint(self, msg):
        if not self.clearance.enabled or not self._valid_stamp(msg.header, 1.5):
            return
        transform = self._base_transform(msg.header, use_stamp=True)
        if transform is None or len(msg.polygon.points) < 3:
            return
        radius = max(math.hypot(*rotate_translate((p.x, p.y, p.z), transform)) for p in msg.polygon.points)
        if math.isfinite(radius) and radius > 0:
            self.clearance_footprint = time.monotonic(), radius

    def _check_clearance(self, now):
        if self.clearance_error:
            return self.clearance_error
        if not self.clearance.enabled:
            return None
        scan_at, surface = self.clearance_scan
        footprint_at, radius = self.clearance_footprint
        if now - scan_at > 0.65 or now - footprint_at > 2.0:
            return "Waiting for a current Nav2 footprint and filtered LiDAR clearance."
        return guard_reason(self.clearance, surface, radius, self.odom[1])

    def _configure_inflation(self):
        key = self.stack_key()
        if key != self.inflation_stack:
            self.inflation_original.clear()
            self.inflation_applied = None
            self.inflation_stack = key
        if not self.clearance.enabled and not self.inflation_original:
            return
        from rcl_interfaces.srv import GetParameters, SetParametersAtomically
        from rclpy.parameter import Parameter

        names = ["inflation_layer.inflation_radius", "inflation_layer.cost_scaling_factor"]
        requested = self.clearance.gap if self.clearance.enabled else None
        radius = math.ceil(self.clearance_footprint[1] * 100) / 100 if requested is not None else None
        signature = (requested, radius)
        if self.inflation_applied == signature:
            return
        self.inflation_applied = None
        try:
            for name, (reader, writer) in self.inflation_clients.items():
                if not reader.service_is_ready() or not writer.service_is_ready():
                    raise RuntimeError(f"{name} parameter services are unavailable")
                if name not in self.inflation_original:
                    response = wait_for(reader.call_async(GetParameters.Request(names=names)), 1.5)
                    if len(response.values) != 2 or any(value.type != Parameter.Type.DOUBLE.value for value in response.values):
                        raise RuntimeError(f"{name} inflation settings were unavailable")
                    self.inflation_original[name] = tuple(value.double_value for value in response.values)
                baseline = self.inflation_original[name]
                target = inflation_for(baseline, radius, requested) if requested is not None else baseline
                params = [Parameter(field, value=value).to_parameter_msg() for field, value in zip(names, target)]
                response = wait_for(writer.call_async(SetParametersAtomically.Request(parameters=params)), 1.5)
                if not response.result.successful:
                    raise RuntimeError(f"{name} rejected inflation settings: {response.result.reason}")
        except (TimeoutError, RuntimeError) as exc:
            raise RuntimeError(f"Could not apply navigation clearance. {exc}") from exc
        self.inflation_applied = signature

    def _map(self, msg):
        self.map = (time.monotonic(), msg)

    def _quip_plan(self, msg):
        self.quip_path = None
        if msg.header.frame_id == "map" and self._valid_stamp(msg.header, 2.0):
            self.quip_path = time.monotonic(), [(p.pose.position.x, p.pose.position.y) for p in msg.poses]

    def _odom(self, msg):
        if self._valid_stamp(msg.header, 0.5):
            v = msg.twist.twist
            received = time.monotonic()
            self.odom = received, math.hypot(v.linear.x, v.linear.y), v.angular.z
            p = msg.pose.pose.position
            self.quip_odometry = (received, p.x, p.y) if math.isfinite(p.x) and math.isfinite(p.y) else None
        else:
            self.quip_odometry = None

    def _runstop(self, msg):
        self.runstop = msg.data
        if msg.data:
            self.runstop_latched = True
            self.disarm()

    def acknowledge_runstop(self):
        if self.runstop is False:
            self.runstop_latched = False

    def _action_status(self, msg):
        self.action_goals = {bytes(entry.goal_info.goal_id.uuid).hex(): entry.status
                             for entry in msg.status_list if 1 <= entry.status <= 3}

    def _controller_status(self, message):
        self.controller_goals = {bytes(entry.goal_info.goal_id.uuid).hex(): entry.status
                                 for entry in message.status_list if entry.status in {1, 2, 3}}

    def _nav_log(self, msg):
        nodes = ("planner_server", "controller_server", "bt_navigator", "behavior_server", "collision_monitor")
        names = msg.name.replace("/", ".").split(".")
        transform_warning = msg.level >= msg.WARN and any(
            term in msg.msg.lower() for term in ("transform", "extrapolat", "frame", "acknowledge goal request")
        )
        if (msg.level >= msg.ERROR or transform_warning) and any(
            name in nodes or name.startswith("bt_navigator_") or "costmap" in name for name in names
        ):
            self.errors.append((time.monotonic(), {"node": msg.name, "message": msg.msg}))

    def _twist(self, msg):
        self.last_twist = (time.monotonic(), msg)

    def _poll_lifecycle(self):
        now = time.monotonic()
        for name, client in self.lifecycle_clients.items():
            pending = self.lifecycle_futures.get(name)
            if pending is not None:
                future, issued = pending
                if future.done():
                    try:
                        self.lifecycles[name] = now, future.result().current_state.id
                    except Exception:
                        self.lifecycles.pop(name, None)
                elif now - issued < 2:
                    continue
                else:
                    client.remove_pending_request(future)
                self.lifecycle_futures.pop(name, None)
            if client.service_is_ready():
                self.lifecycle_futures[name] = client.call_async(self.lifecycle_request()), now

    def _gate(self):
        from geometry_msgs.msg import Twist

        pub = self.cmd
        if pub is None or self.active_mode() != "auto_mapping":
            return
        now = time.monotonic()
        latest = self.last_twist
        if (latest is not None and now - latest[0] < 0.25 and now < self.lease
                and (self.arm_scan is None or self.arm_scan.base_allowed) and self.issue("auto") is None):
            pub.publish(latest[1])
        else:
            pub.publish(Twist())

    def _costmap(self, name, msg):
        self.costmaps[name] = time.monotonic()
        self.costmap_frames[name] = msg.header.frame_id

    def transform_report(self):
        from rclpy.time import Time
        from tf2_ros import TransformException

        result = {}
        for target in sorted({"map", *self.costmap_frames.values()} - {""}):
            key = f"{target} ← base_link"
            try:
                transform = self.tf.lookup_transform(target, "base_link", Time())
                result[key] = "Available" if self._valid_stamp(transform.header, 1.5) else "Transform timestamp is stale"
            except TransformException as exc:
                result[key] = str(exc)
        return result

    def position(self):
        pose = self.map_pose()
        return pose[:2] if pose is not None else None

    def map_pose(self):
        if self.node is None:
            return None
        from rclpy.time import Time
        from tf2_ros import TransformException

        try:
            tf = self.tf.lookup_transform("map", "base_link", Time())
        except TransformException:
            return None
        if not self._valid_stamp(tf.header, 1.5):
            return None
        p = tf.transform.translation
        return p.x, p.y, yaw(tf.transform.rotation)

    def issue(self, kind):
        now = time.monotonic()
        if not self.connected():
            return "Connect to the robot first."
        if self.active_mode() != ("auto_mapping" if kind == "auto" else "navigation"):
            return "The requested navigation mode does not own the robot."
        if self.gamepad_running:
            return "Gamepad teleoperation is running. Stop it before driving autonomously."
        if self.node is None:
            return "Waiting for robot telemetry."
        if self.runstop is not False:
            return "Runstop is engaged or its state is unavailable."
        if self.runstop_latched:
            return "Runstop was engaged during the session. Review the robot before resuming."
        if self.driver_mode != "navigation" or now - self.odom[0] >= 0.7:
            return "Driver mode or odometry is stale or unavailable."
        if now - self.scan >= 1.5:
            return "Filtered LiDAR scan is stale or unavailable."
        clearance_issue = self._check_clearance(now)
        if clearance_issue:
            return clearance_issue
        pose = self.position()
        if pose is None:
            return "Waiting for fresh map-to-base localization."
        if not self.nav.server_is_ready() or not self.planner.server_is_ready():
            return "Waiting for the Nav2 planner and navigator."
        for name in self.lifecycle_clients:
            stamp, state = self.lifecycles.get(name, (0, 0))
            if state != 3 or now - stamp > 2:
                return f"Waiting for active Nav2 {name}."
        if any(now - self.costmaps.get(name, 0) > 4
               for name in ("local_costmap", "global_costmap")):
            return "Waiting for fresh local and global costmaps."
        local_frame = self.costmap_frames.get("local_costmap")
        if local_frame and local_frame not in {"map", "base_link", "base_footprint"}:
            issue = self.transform_report().get(f"{local_frame} ← base_link")
            if issue != "Available":
                return f"Waiting for the Nav2 local costmap transform ({local_frame} ← base_link). {issue}"
        if kind == "auto":
            if not self.map[1] or now - self.map[0] > 12:
                return "Waiting for a fresh SLAM occupancy grid."
            if not allowed(pose, self.bounds, self.keepouts):
                return "Robot pose is outside the permitted exploration area."
            if self.mask_info is None or self.node.count_subscribers("/auto_keepout_mask") < 2:
                return "Waiting for the exploration mask in both costmaps."
            if self.node.count_publishers("/dashboard/auto_cmd_vel") != 1:
                return "Waiting for the Auto Map collision monitor."
            if self.node.count_publishers("/cmd_vel") != 1:
                return "Another velocity publisher is present."
        return None

    def _pose(self, target):
        from geometry_msgs.msg import PoseStamped

        pose = PoseStamped()
        pose.header.frame_id = "map"
        pose.header.stamp = self.node.get_clock().now().to_msg()
        pose.pose.position.x = float(target["x"])
        pose.pose.position.y = float(target["y"])
        yaw = target.get("yaw", 0)
        pose.pose.orientation.z = math.sin(yaw / 2)
        pose.pose.orientation.w = math.cos(yaw / 2)
        return pose

    def send(self, target):
        from nav2_msgs.action import NavigateToPose

        self.disarm()
        kind = "auto" if self.active_mode() == "auto_mapping" else "navigation"
        if kind == "auto" and self.arm_scan is not None and not self.arm_scan.base_allowed:
            raise RuntimeError("Return the arm to its stowed pose before driving.")
        issue = self.issue(kind)
        if issue:
            raise RuntimeError(issue)
        if self.action_goals or self.controller_goals:
            raise RuntimeError("Nav2 still has an active navigation or controller goal.")
        self._configure_inflation()
        issue = self.issue(kind)
        if issue:
            raise RuntimeError(issue)
        goal = NavigateToPose.Goal()
        goal.pose = self._pose(target)
        started = time.monotonic()
        pending = self.nav.send_goal_async(goal)
        self.pending_acceptance = pending
        try:
            handle = wait_for(pending, 3.0)
        except Exception:
            def cancel_late(future):
                handle = future.result()
                if handle and handle.accepted:
                    handle.cancel_goal_async()

            pending.add_done_callback(cancel_late)
            self.emergency_stop()
            raise MotionUnconfirmed("Nav2 acceptance was unconfirmed. Runstop requested.")
        if not handle or not handle.accepted:
            raise ActionRejected("Nav2 rejected the NavigateToPose goal.")
        return NavGoal(handle, lambda: self.odom,
                       lambda: [entry for when, entry in list(self.errors) if when >= started][-10:],
                       self.transform_report, self._stop_controller)

    def _stop_controller(self):
        """Stop a controller action left active after the navigator aborted."""
        if not self.controller_cancel.service_is_ready():
            if self.controller_goals:
                raise RuntimeError("Nav2 controller cancellation service is unavailable.")
            return
        try:
            # Zero UUID and timestamp cancel all FollowPath actions in the owned stack.
            wait_for(self.controller_cancel.call_async(self.controller_cancel_request()), 1.5)
            deadline = time.monotonic() + 1.5
            while self.controller_goals and time.monotonic() < deadline:
                time.sleep(0.025)
        except TimeoutError as exc:
            raise RuntimeError("Nav2 controller cancellation was unconfirmed.") from exc
        if self.controller_goals:
            raise RuntimeError("Nav2 still reports an active controller goal.")

    def confirm_idle(self):
        pending = self.pending_acceptance
        if pending is not None:
            if not pending.done():
                raise RuntimeError("Goal acceptance is still unconfirmed.")
            handle = pending.result()
            if handle and handle.accepted and handle.status not in {4, 5, 6}:
                goal = NavGoal(handle, lambda: self.odom)
                goal.cancel()
        if self.action_goals:
            raise RuntimeError("Nav2 still reports an active goal.")
        if self.controller_goals:
            self._stop_controller()
        confirm_stationary(lambda: self.odom)

    def frontier(self, attempts, deadline, interrupt):
        from nav2_msgs.action import ComputePathToPose

        self._configure_inflation()
        _, grid = self.map
        position = self.position()
        if position is None or grid is None:
            raise RuntimeError("Exploration pose or map disappeared.")
        candidates = frontiers(grid, position, self.bounds, self.keepouts, attempts)
        for target in candidates[:6]:
            left = deadline - time.monotonic()
            if interrupt.is_set() or left <= 0.1:
                return None
            request = ComputePathToPose.Goal()
            request.goal = self._pose(target)
            request.planner_id = "GridBased"
            try:
                handle = wait_for(self.planner.send_goal_async(request), min(left, 1.0))
                if handle and handle.accepted:
                    try:
                        plan = wait_for(handle.get_result_async(), 2.5)
                    except TimeoutError:
                        handle.cancel_goal_async()
                        raise
                    points = [p.pose.position for p in plan.result.path.poses]
                    if plan.status == 4 and points and math.hypot(
                        points[-1].x - target["x"], points[-1].y - target["y"]
                    ) <= 0.15 and all(allowed((p.x, p.y), self.bounds, self.keepouts) for p in points):
                        return target
            except TimeoutError as exc:
                raise RuntimeError("Nav2 planner timed out while validating a frontier.") from exc
        if len(candidates) > 6:
            raise RuntimeError("Six nearby frontier approaches were unreachable. Review the map before resuming.")
        return None

    def renew_motion(self):
        self.lease = time.monotonic() + 0.8

    def disarm(self):
        self.lease = 0
        self.last_twist = None

    def emergency_stop(self):
        from std_srvs.srv import SetBool

        self.disarm()
        if self.node is not None and self.runstop_client.service_is_ready():
            self.runstop_client.call_async(SetBool.Request(data=True))
