"""Stretch-side Monitoring API. Run from the robot's ROS Jazzy workspace."""

import argparse
import logging
import math
import os
import subprocess
from pathlib import Path
from threading import Lock, Thread
from time import monotonic, sleep

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from monitoring_service import Monitoring, register_monitoring

log = logging.getLogger(__name__)


class Robot:
    def __init__(self, app, teleop_unit, managed_teleop=False):
        import rclpy
        from action_msgs.msg import GoalStatusArray
        from action_msgs.srv import CancelGoal
        from diagnostic_msgs.msg import DiagnosticStatus
        from lifecycle_msgs.srv import GetState
        from nav_msgs.msg import Odometry
        from rclpy.context import Context
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
        from sensor_msgs.msg import LaserScan
        from std_msgs.msg import Bool
        from tf2_msgs.msg import TFMessage
        from tf2_ros import Buffer, TransformListener

        self.app = app
        self.pm = app.state.pm
        self.link = app.state.robot_link
        self.teleop_unit = teleop_unit
        self.owner_file = None
        if managed_teleop:
            runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
            self.owner_file = runtime / "stretch-dashboard-teleop.owner"
        self.teleop_started = False
        self.teleop_health = (0, False)
        self.localization_map = None
        self.handoff_pose = None
        self.on_runstop = None
        self.data_lock = Lock()
        self.odom_at = self.still_from = self.localization_at = self.goal_status_at = 0
        self.active_goal = False
        self.lease_at = 0
        self.lease_available = False
        self.latest_scan = None
        self.context = Context()
        rclpy.init(context=self.context)
        self.node = rclpy.create_node("dashboard_monitoring", context=self.context)
        self.tf_buffer = Buffer()
        self.tf_listener = TransformListener(self.tf_buffer, self.node)
        self.node.create_subscription(Odometry, "/wheel_odom", self._odometry, qos_profile_sensor_data)
        self.node.create_subscription(LaserScan, "/scan_filtered", self._scan, qos_profile_sensor_data)
        self.node.create_subscription(TFMessage, "/tf", self._localization, qos_profile_sensor_data)
        self.node.create_subscription(DiagnosticStatus, "/server_lease_holder", self._lease, qos_profile_sensor_data)
        self.node.create_subscription(Bool, "/is_runstopped", self._runstop_observed,
                                      QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.node.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", self._goals,
                                      QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.cancel = self.node.create_client(CancelGoal, "/navigate_to_pose/_action/cancel_goal")
        self.cancel_request = CancelGoal.Request
        self.navigator = self.node.create_client(GetState, "/bt_navigator/get_state")
        self.navigator_request = GetState.Request
        self.executor = SingleThreadedExecutor(context=self.context)
        self.executor.add_node(self.node)
        Thread(target=self.executor.spin, daemon=True).start()

    def _fresh(self, item, limit, future_tolerance=0.1):
        stamp = item.header.stamp
        now = self.node.get_clock().now().nanoseconds * 1e-9
        age = now - (stamp.sec + stamp.nanosec * 1e-9)
        return stamp.sec > 0 and -future_tolerance <= age < limit

    def _odometry(self, msg):
        now = monotonic()
        with self.data_lock:
            if msg.child_frame_id.lstrip("/") not in ("base_link", "base_footprint") or not self._fresh(msg, 0.5):
                self.odom_at = self.still_from = 0
                return
            linear, angular = msg.twist.twist.linear, msg.twist.twist.angular
            slow = (math.hypot(linear.x, linear.y, linear.z) < 0.01 and
                    math.hypot(angular.x, angular.y, angular.z) < 0.02)
            if not slow:
                self.still_from = 0
            elif not self.still_from or now - self.odom_at > 0.5:
                self.still_from = now
            self.odom_at = now

    def _scan(self, msg):
        with self.data_lock:
            self.latest_scan = msg

    def _localization(self, message):
        if any(t.header.frame_id.lstrip("/") == "map" and
               t.child_frame_id.lstrip("/") in ("odom", "wheel_odom", "base_link", "base_footprint") and
               self._fresh(t, 2, future_tolerance=1.0)
               for t in message.transforms):
            with self.data_lock:
                self.localization_at = monotonic()

    def _goals(self, message):
        with self.data_lock:
            self.active_goal = any(s.status in (1, 2, 3) for s in message.status_list)
            self.goal_status_at = monotonic()

    def _lease(self, message):
        values = {entry.key: entry.value for entry in message.values}
        with self.data_lock:
            self.lease_at = monotonic()
            self.lease_available = (values.get("lease_holder") == "ros2_driver" or
                                    values.get("lease_expired", "").lower() == "true")

    def driver_lease_available(self):
        publishers = self.node.get_publishers_info_by_topic("/server_lease_holder")
        with self.data_lock:
            return (len(publishers) == 1 and publishers[0].node_name == "stretch_driver" and
                    self.lease_available and monotonic() - self.lease_at < 0.75)

    def stationary(self):
        now = monotonic()
        with self.data_lock:
            return bool(self.still_from and now - self.odom_at < 0.5 and now - self.still_from >= 1.0)

    def _runstop_observed(self, message):
        if message.data and self.on_runstop is not None:
            self.on_runstop()

    def runstop(self, engaged):
        from stretch4_nav_webapp.robot_status import get_readiness, set_runstop
        current = get_readiness()
        if (current.get("server_ok") is True and current.get("runstop_engaged") is engaged
                and (current.get("reading_age") or 0) < 1.5):
            return
        result = set_runstop(engaged)
        if result.get("runstop_engaged") is not engaged:
            cause = result.get("runstop_cause")
            state = "engagement" if engaged else "release"
            raise RuntimeError(f"Stretch did not confirm Runstop {state}" + (f" ({cause})." if cause else "."))

    def confirm_teleop_enable(self):
        # Called only for a successful operator Enable controls request.
        # Wait for the ROS subscriber to corroborate the body server release.
        telemetry = self.app.state.automation.robot
        if self.localization_map and telemetry.node is not None:
            deadline = monotonic() + 1.0
            while telemetry.runstop is not False and monotonic() < deadline:
                sleep(0.025)
            if telemetry.runstop is False and self.source() == "teleoperate":
                telemetry.acknowledge_runstop()

    def _teleop_unit(self, command, timeout):
        return subprocess.run(["systemctl", "--user", command, self.teleop_unit],
                              timeout=timeout, capture_output=True, text=True)

    def _unit_state(self):
        return self._teleop_unit("is-active", 5).stdout.strip()

    def perception_context(self):
        if not self.teleop_started:
            return None
        # Bound systemd queries across the independent camera workers.
        checked, active = self.teleop_health
        if monotonic() - checked >= 0.5:
            try:
                active = self._unit_state() == "active"
            except (OSError, subprocess.TimeoutExpired):
                active = False
            self.teleop_health = monotonic(), active
        return ("teleoperate", self.localization_map) if active and self.teleop_started else None

    def source(self):
        nav = self.pm.active_mode
        unit = self._unit_state()
        if nav in {"mapping", "auto_mapping"} or self.pm.stopping_mode:
            raise RuntimeError("Stop mapping before switching modes.")
        if unit == "active" and self.teleop_started and nav == "navigation":
            raise RuntimeError("Both services are running. Stop the external launcher on Stretch.")
        if unit == "active" and self.teleop_started:
            return "teleoperate"
        if unit not in ("inactive", "failed"):
            raise RuntimeError("The Teleoperation unit is active outside this supervisor or has an unknown state.")
        if nav == "navigation":
            return "patrol"
        return None

    def validate_target(self, mode, map_name):
        from stretch4_nav_webapp.paths import occupancy_yaml
        if self.pm.active_mode in {"mapping", "auto_mapping"} or self.pm.stopping_mode:
            raise HTTPException(409, "Stop mapping before switching modes.")
        if mode == "patrol" or map_name:
            if not map_name or Path(map_name).name != map_name or map_name in (".", ".."):
                raise HTTPException(400, "Load a saved map before selecting Patrol.")
            if not occupancy_yaml(self.app.state.maps_dir, map_name).is_file():
                raise HTTPException(400, "Set up the saved map before selecting Patrol.")

    def validate_reset(self):
        if self.pm.active_mode in {"mapping", "auto_mapping"}:
            raise HTTPException(409, "Stop mapping before resetting drive modes.")

    def reset_modes(self):
        self.validate_reset()
        if self.pm.active_mode == "navigation":
            self.stop_source("patrol")
        if self.teleop_started:
            self.stop_source("teleoperate")
        self.handoff_pose = None
        if self._unit_state() not in ("inactive", "failed"):
            raise RuntimeError("Teleoperation is owned by another launcher. Stop it there to finish the reset.")

    def cancel_motion(self, source):
        if source != "patrol":
            return  # Runstop has already revoked motion at the robot body server.
        from stretch4_nav_webapp.nav_actions import cancel_docking, dock_status
        cancel_docking()
        if not self.cancel.wait_for_service(timeout_sec=2):
            with self.data_lock:
                active = self.active_goal
            # A partially started stack may have no navigator or action status
            # publisher. The handoff still requires stopped odometry and teardown.
            if (not active and self.node.count_publishers("/navigate_to_pose/_action/status") == 0 and
                    dock_status()["state"] not in ("active", "cancelling")):
                return
            raise RuntimeError("Nav2 did not acknowledge cancellation. Runstop is engaged.")
        requested_at = monotonic()
        future = self.cancel.call_async(self.cancel_request())  # Zero ID/stamp cancels all goals.
        deadline = monotonic() + 6
        while monotonic() < deadline:
            if future.done():
                reply = future.result()
                with self.data_lock:
                    settled = not self.active_goal
                    if reply.return_code == 0:
                        settled = settled and self.goal_status_at >= requested_at
                if (reply.return_code in (0, 1) and settled and
                        dock_status()["state"] not in ("active", "cancelling")):
                    return
            sleep(0.1)
        raise RuntimeError("Navigation still reports an active goal. Runstop is engaged.")

    def cancel_after_stop(self):
        try:
            if self.pm.active_mode == "navigation":
                self.cancel_motion("patrol")
        except Exception:
            # The confirmed Runstop stays latched, and enable checks for any active goal.
            pass

    def _save_handoff_pose(self):
        from rclpy.time import Time
        from tf2_ros import TransformException

        self.handoff_pose = None
        with self.data_lock:
            localized = monotonic() - self.localization_at < 3
        if not localized or not self.localization_map:
            return
        try:
            transform = self.tf_buffer.lookup_transform("map", "base_footprint", Time())
        except TransformException:
            return
        if not self._fresh(transform, 2, future_tolerance=1.0):
            return
        p, q = transform.transform.translation, transform.transform.rotation
        yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
        self.handoff_pose = (self.localization_map, (p.x, p.y, yaw))

    def stop_source(self, source):
        if source == "teleoperate":
            mapper = self.app.state.teleop_mapper
            mapper.finish(True)
            if mapper.thread is not None:
                mapper.thread.join(timeout=5)
        self._save_handoff_pose()
        self.localization_map = None
        if source == "patrol":
            automation = self.app.state.automation
            with automation.lock:
                self.pm.stop_mode()
                automation.navigation_stopped()
            return
        self.pm.stop("teleoperate:localization")
        result = self._teleop_unit("stop", 60)
        if result.returncode or self._unit_state() not in ("inactive", "failed"):
            raise RuntimeError("Teleoperation failed to shut down. Runstop is engaged.")
        self.teleop_started = False
        if self.owner_file is not None:
            self.owner_file.unlink(missing_ok=True)

    def wait_for_driver_exit(self):
        deadline = monotonic() + 12
        absent_from = monotonic()
        while monotonic() < deadline:
            nodes = {name for name, _ in self.node.get_node_names_and_namespaces()}
            if self.node.count_publishers("/wheel_odom") or nodes & {
                "stretch_driver", "bt_navigator", "controller_server", "amcl", "pointcloud_to_laserscan",
            }:
                absent_from = monotonic()
            elif monotonic() - absent_from >= 2:
                return
            sleep(0.1)
        raise RuntimeError("The previous motion stack is still present. Runstop is engaged.")

    def start_source(self, mode, map_name):
        from stretch4_nav_webapp.modes import get_mode
        from stretch4_nav_webapp.paths import layer_paths, occupancy_yaml
        from stretch4_nav_webapp.nav_actions import set_initial_pose
        maps = self.app.state.maps_dir
        seed = self.handoff_pose[1] if self.handoff_pose and self.handoff_pose[0] == map_name else None
        self.handoff_pose = None
        with self.data_lock:
            self.odom_at = self.still_from = self.localization_at = self.goal_status_at = 0
            self.active_goal = False
            self.latest_scan = None
        self.link.connect()
        if mode == "teleoperate":
            # The cameras can be running while neither drive mode is selected.
            # Release their devices before Web Teleoperation starts its own feeds.
            for name in tuple(self.pm.processes):
                if name == "camera" or name.startswith("camera:"):
                    self.pm.stop(name)
            if self._unit_state() not in ("inactive", "failed"):
                raise RuntimeError("Teleoperation is already running. Runstop is engaged.")
            if self.owner_file is not None:
                start = Path("/proc/self/stat").read_text().rsplit(") ", 1)[1].split()[19]
                pending = self.owner_file.with_suffix(f".owner.{os.getpid()}")
                pending.write_text(f"{os.getpid()} {start}\n")
                pending.replace(self.owner_file)
            self.teleop_health = (0, False)
            self.teleop_started = True
            try:
                result = self._teleop_unit("start", 130)
                if result.returncode or self._unit_state() != "active":
                    raise RuntimeError("Teleoperation failed to start. Runstop is engaged.")
                launch = Path(__file__).with_name("teleop_localization.launch.py").resolve()
                command = ["ros2", "launch", str(launch)]
                if map_name:
                    command.append(f"map_yaml:={occupancy_yaml(maps, map_name)}")
                if seed:
                    command.append("initial_pose:=" + " ".join(map(str, seed)))
                self.pm.start("teleoperate:localization", command)
                self.localization_map = map_name
                if map_name:
                    self.app.state.automation.robot.start()
                    self.app.state.teleop_mapper.start(map_name)
            except Exception:
                self.stop_source("teleoperate")
                raise
            return
        get_mode("navigation").start(self.app.state.ctx, map_name=map_name,
                                     use_keepout=layer_paths(maps, map_name, "keepout")[1].is_file(),
                                     use_speed=layer_paths(maps, map_name, "speed")[1].is_file())
        self.localization_map = map_name
        if seed:
            try:
                set_initial_pose(*seed)
            except Exception:
                log.warning("Could not carry localization into Patrol", exc_info=True)

    def _check_patrol_scan(self):
        from rclpy.time import Time

        # Match the collision monitor's input frame, motion compensation and
        # one-second source timeout. A single recent scan does not prove the
        # source is keeping up.
        deadline = monotonic() + 8
        healthy_since = None
        while monotonic() < deadline:
            with self.data_lock:
                scan = self.latest_scan
            if scan is None or not scan.ranges or not self._fresh(scan, 1.0):
                issue = "Filtered LiDAR scans are missing or older than the collision monitor's one-second limit."
            elif not self.tf_buffer.can_transform_full(
                "base_footprint", Time(), scan.header.frame_id, Time.from_msg(scan.header.stamp), "wheel_odom"
            ):
                issue = "The filtered LiDAR scan cannot be transformed to Stretch's base."
            else:
                issue = None

            now = monotonic()
            if issue:
                healthy_since = None
            elif healthy_since is None:
                healthy_since = now
            elif now - healthy_since >= 3:
                return
            sleep(0.05)

        raise RuntimeError(issue or "Filtered LiDAR did not stay fresh and transformable for three seconds.")

    def check_ready(self, mode, map_name):
        from stretch4_nav_webapp.robot_status import get_readiness
        from stretch4_nav_webapp.nav_actions import dock_status
        if self.source() != mode or self.node.count_publishers("/wheel_odom") != 1 or not self.stationary():
            raise RuntimeError("Wait for one active driver and a stationary base with fresh odometry.")
        ready = get_readiness()
        if ready.get("server_ok") is not True:
            raise RuntimeError("Waiting for the Stretch body server.")
        if ready.get("homed") is not True:
            raise RuntimeError("Stretch needs homing. Reset modes, then home Stretch before enabling controls.")
        if ready.get("plugged_in") is not False:
            raise RuntimeError("Disconnect the charger before enabling controls.")
        if ready.get("busy") or ready.get("gamepad_running"):
            raise RuntimeError("Finish the robot action or stop the gamepad before enabling controls.")
        if mode == "teleoperate" and not self.driver_lease_available():
            raise RuntimeError("Wait for the Teleoperation driver lease.")
        if mode == "patrol":
            with self.data_lock:
                localized = monotonic() - self.localization_at < 3
                active_goal = self.active_goal
            if (self.app.state.ctx.extras.get("nav_map_name") != map_name or not localized or active_goal or
                    dock_status()["state"] in ("active", "cancelling")):
                raise RuntimeError("Confirm localization on the selected map and clear any active goal.")
            if not self.navigator.wait_for_service(timeout_sec=2):
                raise RuntimeError("Wait for the Navigation service to become active.")
            future = self.navigator.call_async(self.navigator_request())
            deadline = monotonic() + 2
            while not future.done() and monotonic() < deadline:
                sleep(0.05)
            if not future.done() or future.result().current_state.label != "active":
                raise RuntimeError("Wait for the Navigation service to become active.")
            self._check_patrol_scan()
        if not self.stationary():
            raise RuntimeError("Stretch no longer reports a stationary base.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Stretch's trusted LAN address")
    parser.add_argument("--maps-dir", help="Saved map library for this session")
    parser.add_argument("--teleop-unit", required=True, help="systemd user service for the Teleoperation stack")
    parser.add_argument("--rosbridge-port", type=int, default=9091)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    if args.teleop_unit.startswith("-") or not args.teleop_unit.endswith(".service"):
        parser.error("--teleop-unit must name a systemd user .service")

    import uvicorn
    from starlette.concurrency import run_in_threadpool
    from starlette.middleware.cors import CORSMiddleware
    from stretch4_nav_webapp.app import create_app, load_config
    from stretch4_nav_webapp.process_manager import ProcessManager, _load_robot_env
    from stretch4_nav_webapp.robot_link import RobotLink
    os.environ.update(_load_robot_env())
    unit = subprocess.run([
        "systemctl", "--user", "show", "-p", "LoadState", "-p", "KillMode",
        "-p", "Restart", "-p", "Type", "--", args.teleop_unit,
    ], timeout=5, check=True, capture_output=True, text=True)
    properties = dict(line.split("=", 1) for line in unit.stdout.splitlines() if "=" in line)
    unit_type = properties.pop("Type", None)
    if properties != {"LoadState": "loaded", "KillMode": "control-group", "Restart": "no"}:
        parser.error("The Teleoperation unit must be loaded with KillMode=control-group and Restart=no")
    config = load_config()
    config["rosbridge_port"] = args.rosbridge_port
    processes = ProcessManager()
    app = create_app(config=config, maps_dir=args.maps_dir, process_manager=processes,
                     robot_link=RobotLink(processes, config, connected=False))
    robot = Robot(app, args.teleop_unit,
                  managed_teleop=(args.teleop_unit == "stretch-monitor-teleop.service" and unit_type == "notify"))
    from stretch4_nav_webapp.patrol_mapping import PatrolMap
    automation = app.state.automation
    def teleop_sample():
        status = monitor.snapshot()
        if (status["mode"] != "teleoperate" or status["phase"] != "ready" or status["stopped"]
                or robot.perception_context() is None or monotonic() - robot.localization_at >= 3):
            return None
        return automation.robot.patrol_sample(teleoperate=True)

    app.state.teleop_mapper = PatrolMap(app.state.maps_dir, teleop_sample, automation.lock)
    app.state.teleop_context = robot.perception_context
    monitor = Monitoring(robot)
    robot.on_runstop = monitor.observe_runstop
    register_monitoring(app, monitor)

    @app.middleware("http")
    async def guard_navigation(request, call_next):
        path = request.url.path
        status = monitor.snapshot()
        if request.method == "POST" and not path.startswith("/api/monitoring"):
            locked = status["phase"] != "idle"
            patrol = status["mode"] == "patrol"
            nav_motion = path in ("/api/navigation/goal", "/api/navigation/route", "/api/navigation/dock", "/api/navigation/undock",
                                  "/api/navigation/dock/discover/start", "/api/navigation/patrol",
                                  "/api/navigation/patrol/lab-round-trip") or path.startswith("/api/navigation/presentation/")
            lifecycle = path.startswith(("/api/modes/", "/api/mapping/auto/")) or path in (
                "/api/robot/connection", "/api/robot/home", "/api/robot/stow", "/api/robot/runstop")
            if locked and path == "/api/robot/runstop":
                try:
                    engaged = (await request.json())["engaged"]
                    if not isinstance(engaged, bool):
                        raise ValueError
                except (TypeError, ValueError, KeyError):
                    return JSONResponse({"detail": "Runstop requires a boolean engaged value."}, status_code=422)
                try:
                    if engaged:
                        await run_in_threadpool(monitor.stop)
                    elif patrol:
                        await run_in_threadpool(monitor.enable)
                    else:
                        raise HTTPException(409, "Open Control and enable the connected operator to release Runstop.")
                except HTTPException as error:
                    return JSONResponse({"detail": error.detail}, status_code=error.status_code)
                return JSONResponse({"ok": True, "runstop_engaged": engaged})
            if locked and (lifecycle or (nav_motion and (not patrol or status["phase"] != "ready"))
                           or (path.startswith("/api/camera/") and not patrol)):
                return JSONResponse({"detail": "Use Monitoring to change robot control while the supervisor owns the stack."}, status_code=409)
        return await call_next(request)

    # Keep CORS outside the guard so a rejected command reaches the browser intact.
    cors = next(item for item in app.user_middleware if item.cls is CORSMiddleware)
    app.user_middleware.remove(cors)
    app.user_middleware.insert(0, cors)

    try:
        uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False)
    finally:
        try:
            if monitor.snapshot()["phase"] != "idle":
                try:
                    robot.runstop(True)
                finally:
                    if robot.teleop_started:
                        robot.stop_source("teleoperate")
        finally:
            processes.stop_all()
            robot.executor.shutdown()
            robot.context.try_shutdown()


if __name__ == "__main__":
    main()
