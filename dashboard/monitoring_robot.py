"""Stretch-side Monitoring API. Run from the robot's ROS Jazzy workspace."""

import argparse
from asyncio import Lock as AsyncLock
from contextlib import asynccontextmanager
import logging
import math
import os
from pathlib import Path
from threading import Lock, Thread
from time import monotonic, sleep

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from monitoring_service import Monitoring, register_monitoring
from robot_lifecycle import (
    MOTION_NODES, TELEOP_LOG, TeleopService, listening, motion_processes, require_free_ports,
)

logger = logging.getLogger(__name__)


class Robot:
    def __init__(self, app, teleop):
        import rclpy
        from action_msgs.msg import GoalStatusArray
        from action_msgs.srv import CancelGoal
        from diagnostic_msgs.msg import DiagnosticStatus
        from lifecycle_msgs.srv import GetState
        from nav2_msgs.action import NavigateToPose
        from nav_msgs.msg import Odometry
        from rclpy.action import ActionClient
        from rclpy.context import Context
        from rclpy.executors import SingleThreadedExecutor
        from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
        from std_msgs.msg import Bool
        from tf2_msgs.msg import TFMessage

        self.app = app
        self.pm = app.state.pm
        self.link = app.state.robot_link
        self.teleop = teleop
        self.data_lock = Lock()
        self.odom_at = self.still_from = self.localization_at = self.goal_status_at = 0
        self.quip_position = None
        self.physical_runstop = None
        self.active_goal = False
        self.lease_at = 0
        self.lease_holder = None
        self.lease_available = False
        self.context = Context()
        rclpy.init(context=self.context)
        self.node = rclpy.create_node("dashboard_monitoring", context=self.context)
        self.node.create_subscription(Odometry, "/wheel_odom", self._odometry, qos_profile_sensor_data)
        self.node.create_subscription(TFMessage, "/tf", self._localization, qos_profile_sensor_data)
        self.node.create_subscription(DiagnosticStatus, "/server_lease_holder", self._lease,
                                      qos_profile_sensor_data)
        self.node.create_subscription(GoalStatusArray, "/navigate_to_pose/_action/status", self._goals,
                                      QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.node.create_subscription(Bool, "/is_runstopped", lambda msg: setattr(self, "physical_runstop", msg.data),
                                      QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL))
        self.cancel = self.node.create_client(CancelGoal, "/navigate_to_pose/_action/cancel_goal")
        self.cancel_request = CancelGoal.Request
        self.navigator = self.node.create_client(GetState, "/bt_navigator/get_state")
        self.navigator_request = GetState.Request
        self.navigate = ActionClient(self.node, NavigateToPose, "/navigate_to_pose")
        self.navigate_goal = NavigateToPose.Goal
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
            p = msg.pose.pose.position
            self.quip_position = (p.x, p.y)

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
        values = {pair.key: pair.value for pair in message.values}
        holder = values.get("lease_holder")
        expired = values.get("lease_expired", "").lower()
        with self.data_lock:
            self.lease_at = monotonic()
            self.lease_holder = holder
            self.lease_available = bool(holder and (holder == "ros2_driver" or expired == "true"))

    def driver_lease(self):
        owners = self.node.get_publishers_info_by_topic("/server_lease_holder")
        with self.data_lock:
            available = (len(owners) == 1 and owners[0].node_name == "stretch_driver" and
                         self.lease_available and monotonic() - self.lease_at < 0.75)
            return dict(holder=self.lease_holder, available=available)

    def stationary(self):
        now = monotonic()
        with self.data_lock:
            return bool(self.still_from and now - self.odom_at < 0.5 and now - self.still_from >= 1.0)

    def runstop(self, engaged):
        from stretch4_nav_webapp.robot_status import set_runstop
        result = set_runstop(engaged)
        if result.get("runstop_engaged") is not engaged:
            raise RuntimeError("The robot did not confirm the requested Runstop state.")
        if engaged:
            with self.data_lock:
                self.still_from = 0

    def source(self):
        nav = self.pm.active_mode
        if nav == "mapping" or self.pm.stopping_mode:
            raise RuntimeError("Stop mapping before switching modes.")
        if self.teleop.owned and self.teleop.state() == "active":
            if nav == "navigation":
                raise RuntimeError("Both motion stacks are running. Runstop is engaged.")
            return "teleoperate"
        if not self.teleop.owned:
            self.teleop.assert_inactive()
        if nav == "navigation":
            return "patrol"
        return None

    def motion_conflicts(self):
        conflicts = motion_processes()
        nodes = self.node.get_node_names_and_namespaces()
        conflicts.extend(f"ROS node {namespace.rstrip('/')}/{name}"
                         for name, namespace in nodes if name in MOTION_NODES)
        owners = self.node.get_publishers_info_by_topic("/wheel_odom")
        conflicts.extend(f"/wheel_odom from {owner.node_namespace.rstrip('/')}/{owner.node_name}"
                         for owner in owners)
        return conflicts

    def assert_no_external_motion(self):
        self.teleop.assert_inactive()
        conflicts = self.motion_conflicts()
        if conflicts:
            raise RuntimeError(
                "Motion stack still present: " + ", ".join(conflicts) +
                ". Stop the identified launcher or Test Kit driver. For gamepad autostart, "
                "stop app-stretch_gamepad_teleop@autostart.service and close its own terminal."
            )

    def check_driver(self):
        drivers = [(name, ns) for name, ns in self.node.get_node_names_and_namespaces()
                   if name == "stretch_driver"]
        publishers = self.node.get_publishers_info_by_topic("/wheel_odom")
        if len(drivers) != 1 or len(publishers) != 1 or (
            publishers[0].node_name, publishers[0].node_namespace
        ) != drivers[0]:
            raise RuntimeError(
                f"Expected one stretch_driver publishing /wheel_odom "
                f"(found {len(drivers)} drivers and {len(publishers)} publishers)."
            )

    def validate_target(self, mode, map_name):
        from stretch4_nav_webapp.paths import occupancy_yaml
        if self.pm.active_mode == "mapping" or self.pm.stopping_mode:
            raise HTTPException(409, "Stop mapping before switching modes.")
        if mode == "patrol":
            if not map_name or Path(map_name).name != map_name or map_name in (".", ".."):
                raise HTTPException(400, "Load a saved map before selecting Patrol.")
            if not occupancy_yaml(self.app.state.maps_dir, map_name).is_file():
                raise HTTPException(400, "Set up the saved map before selecting Patrol.")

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

    def stop_source(self, source):
        if source == "patrol":
            self.pm.stop_mode()
            return
        self.teleop.stop()

    def prepare_handoff(self):
        self.teleop.assert_inactive()
        self.pm.stop_mode()  # Also stop any dashboard-owned on-demand camera.

    def wait_for_driver_exit(self):
        deadline = monotonic() + 12
        absent_from = monotonic()
        while monotonic() < deadline:
            if self.motion_conflicts():
                absent_from = monotonic()
            elif monotonic() - absent_from >= 2:
                return
            sleep(0.2)
        self.assert_no_external_motion()
        raise RuntimeError("Motion processes did not stay absent. Runstop is engaged.")

    def start_source(self, mode, map_name):
        from stretch4_nav_webapp.modes import get_mode
        from stretch4_nav_webapp.paths import layer_paths
        with self.data_lock:
            self.odom_at = self.still_from = self.localization_at = self.goal_status_at = 0
            self.active_goal = False
            self.lease_at = 0
        self.assert_no_external_motion()
        self.link.connect()
        if mode == "teleoperate":
            self.teleop.start()
            return
        maps = self.app.state.maps_dir
        get_mode("navigation").start(self.app.state.ctx, map_name=map_name,
                                     use_keepout=layer_paths(maps, map_name, "keepout")[1].is_file(),
                                     use_speed=layer_paths(maps, map_name, "speed")[1].is_file())

    def cleanup_failed_start(self, mode):
        if mode == "teleoperate":
            self.teleop.stop()
        else:
            self.pm.stop_mode()
            # A companion can fail to spawn before ProcessManager records the mode.
            for name in list(self.pm.processes):
                if name == "mode:navigation" or name.startswith("mode:navigation:"):
                    self.pm.stop(name)

    def wait_for_start(self, mode, check_interrupted):
        deadline = monotonic() + 30
        detail = "The driver did not publish fresh stationary odometry."
        while monotonic() < deadline:
            check_interrupted()
            if mode == "teleoperate" and self.teleop.state() != "active":
                raise RuntimeError(f"Web Teleoperation exited. See {TELEOP_LOG}.")
            if mode == "patrol" and not self.pm.processes["mode:navigation"].running:
                raise RuntimeError("Navigation exited. See /tmp/stretch4_nav_webapp_mode_navigation.log.")
            try:
                self.check_driver()
                if self.stationary():
                    return
                detail = "The driver did not publish fresh stationary odometry."
            except RuntimeError as error:
                detail = str(error)
            sleep(0.25)
        raise RuntimeError(detail)

    def patrol_localized(self):
        with self.data_lock:
            return bool(self.localization_at and monotonic() - self.localization_at < 3)

    def check_ready(self, mode, map_name):
        from stretch4_nav_webapp.robot_status import get_readiness
        from stretch4_nav_webapp.nav_actions import dock_status
        if self.source() != mode:
            raise RuntimeError("The requested motion stack is no longer active.")
        self.check_driver()
        if not self.stationary():
            raise RuntimeError("Wait for a stationary base with fresh odometry.")
        ready = get_readiness()
        if ready.get("server_ok") is not True:
            raise RuntimeError(ready.get("error") or "No current status from the Stretch body server.")
        if ready.get("homed") is not True:
            raise RuntimeError("Stretch has not confirmed homing.")
        if ready.get("busy"):
            raise RuntimeError(f"Wait for the current robot action: {ready['busy']}.")
        if not self.driver_lease()["available"]:
            raise RuntimeError("Wait for the driver lease. Close competing operator or gamepad sessions.")
        if mode == "patrol":
            if not self.navigator.wait_for_service(timeout_sec=2):
                raise RuntimeError("Wait for the Navigation service to become active.")
            future = self.navigator.call_async(self.navigator_request())
            deadline = monotonic() + 2
            while not future.done() and monotonic() < deadline:
                sleep(0.05)
            if not future.done() or future.result().current_state.label != "active":
                raise RuntimeError("Wait for the Navigation service to become active.")
            loaded = self.app.state.ctx.extras.get("nav_map_name")
            if loaded != map_name:
                raise RuntimeError(f"Navigation loaded {loaded!r}, but patrol selected {map_name!r}.")
            if not self.patrol_localized():
                raise RuntimeError("No current map transform from localization. Use Set pose at Stretch's actual position and heading.")
            with self.data_lock:
                if self.active_goal:
                    raise RuntimeError("A navigation goal is still active. Cancel it before enabling patrol.")
            if dock_status()["state"] in ("active", "cancelling"):
                raise RuntimeError("A docking action is still active. Wait for docking to finish or cancel it.")
        self.check_driver()
        if not self.stationary():
            raise RuntimeError("Stretch no longer reports a stationary base.")


    def patrol_route(self, map_name):
        from stretch4_nav_webapp.maps_api import load_locations

        saved = load_locations(self.app.state.maps_dir, map_name)
        try:
            route = [
                {"name": item["name"], "x": float(item["x"]), "y": float(item["y"]),
                 "yaw": float(item.get("yaw", 0))}
                for item in saved
            ]
            if any(not isinstance(item["name"], str) or not item["name"].strip() or
                   not all(math.isfinite(item[k]) for k in ("x", "y", "yaw")) for item in route):
                raise ValueError
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("The selected map has an invalid saved patrol location.") from error
        if len({(item["x"], item["y"]) for item in route}) < 2:
            raise ValueError("Save at least two distinct locations in Navigation setup before starting patrol.")
        return route

    def patrol_zones(self, map_name):
        from stretch4_nav_webapp.maps_api import load_layer, load_semantic_regions

        root = self.app.state.maps_dir
        layer = load_layer(root, map_name, "semantic")
        names = {r["id"]: r["name"].strip().lower() for r in load_semantic_regions(root, map_name)}
        return layer, names

    def check_patrol_entry(self):
        from stretch4_nav_webapp.nav_actions import dock_status

        with self.data_lock:
            active_goal = self.active_goal
        if active_goal or dock_status()["state"] in ("active", "cancelling"):
            raise RuntimeError("Clear the active Navigation goal before starting the patrol route.")
        self.check_patrol_progress()

    def check_patrol_progress(self):
        from stretch4_nav_webapp.robot_status import get_readiness

        self.check_driver()
        now = monotonic()
        with self.data_lock:
            if now - self.odom_at >= 0.5 or now - self.localization_at >= 3:
                raise RuntimeError("Lost fresh odometry or map localization.")
        if not self.driver_lease()["available"]:
            raise RuntimeError("The Navigation driver lost its motion lease.")
        status = get_readiness()
        if (status.get("server_ok") is not True or status.get("homed") is not True
                or status.get("runstop_engaged") is not False):
            raise RuntimeError("Stretch is no longer ready for autonomous motion.")

    def check_patrol2_motion(self):
        # Nav2 owns planning, collision avoidance and recovery during a leg.
        now = monotonic()
        with self.data_lock:
            if (self.physical_runstop is not False or now - self.odom_at >= 0.5
                    or now - self.localization_at >= 3 or not self.lease_available
                    or now - self.lease_at >= 0.75):
                raise RuntimeError("Patrol 2.0 lost motion readiness, position, or driver ownership.")

    def patrol_leg(self, location, stopped, pause=None):
        from action_msgs.msg import GoalStatus
        from stretch4_nav_webapp.nav_actions import yaw_to_quaternion

        check_motion = self.check_patrol2_motion if pause is not None else self.check_patrol_progress
        check_motion()
        if stopped.is_set() or (pause and pause.is_set()):
            return
        if not self.navigate.wait_for_server(timeout_sec=2):
            raise RuntimeError("NavigateToPose is unavailable.")
        if stopped.is_set() or (pause and pause.is_set()):
            return
        goal = self.navigate_goal()
        goal.pose.header.frame_id = "map"
        goal.pose.header.stamp = self.node.get_clock().now().to_msg()
        goal.pose.pose.position.x = location["x"]
        goal.pose.pose.position.y = location["y"]
        for key, value in yaw_to_quaternion(location["yaw"]).items():
            setattr(goal.pose.pose.orientation, key, value)
        sent = self.navigate.send_goal_async(goal)
        deadline = monotonic() + 5
        while not sent.done() and monotonic() < deadline:
            sleep(0.1)
        if not sent.done():
            def cancel_late(future):
                handle = future.result()
                if handle and handle.accepted:
                    handle.cancel_goal_async()

            sent.add_done_callback(cancel_late)
            raise RuntimeError("NavigateToPose did not acknowledge the patrol goal.")
        handle = sent.result()
        if not handle or not handle.accepted:
            raise RuntimeError(f"Navigation rejected {location['name']}.")
        try:
            result = handle.get_result_async()
            while not stopped.is_set() and not result.done() and not (pause and pause.is_set()):
                check_motion()
                stopped.wait(0.25)
            if stopped.is_set():
                handle.cancel_goal_async()
                return False
            elif pause and pause.is_set():
                handle.cancel_goal_async()
                deadline = monotonic() + 5
                while not result.done():
                    if stopped.wait(0.1):
                        return False
                    if monotonic() >= deadline:
                        raise RuntimeError("Navigation did not confirm goal cancellation.")
                if result.result().status not in (GoalStatus.STATUS_CANCELED, GoalStatus.STATUS_SUCCEEDED):
                    raise RuntimeError("Navigation failed during the alert pause.")
                return result.result().status == GoalStatus.STATUS_SUCCEEDED
            elif result.result().status != GoalStatus.STATUS_SUCCEEDED:
                outcome = result.result()
                reason = getattr(outcome.result, "error_msg", "") or f"Nav2 action status {outcome.status}"
                raise RuntimeError(f"Navigation could not reach {location['name']}: {reason}")
            return True
        except Exception:
            handle.cancel_goal_async()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="Stretch's trusted LAN address")
    parser.add_argument("--rosbridge-port", type=int, default=9091)
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    import uvicorn
    from starlette.concurrency import run_in_threadpool
    from stretch4_nav_webapp.app import create_app, load_config
    from stretch4_nav_webapp.process_manager import ProcessManager, _load_robot_env
    from stretch4_nav_webapp.robot_link import RobotLink
    from stretch4_nav_webapp.modes.base import shlex_split_launch

    class DashboardLink(RobotLink):
        def connect(self):
            # Upstream RobotLink.connect also kills orphan ROS launches and bridges.
            with self._lock:
                bridge = self.pm.processes.get("rosbridge")
                if self.connected and bridge and bridge.running:
                    return
                self.connected = False
                port = self.config["rosbridge_port"]
                require_free_ports(port)
                command = shlex_split_launch(self.config["launches"]["rosbridge"],
                                             rosbridge_port=str(port))
                command += ["-p", f"address:={args.host}", "-r", "__node:=dashboard_rosbridge"]
                bridge = self.pm.start("rosbridge", command)
                deadline = monotonic() + 6
                while monotonic() < deadline and bridge.running:
                    if listening(port, hosts=(args.host,)):
                        self.connected = True
                        return
                    sleep(0.1)
                self.pm.stop("rosbridge")
                raise RuntimeError("Dashboard ROSBridge could not start. "
                                   "See /tmp/stretch4_nav_webapp_rosbridge.log.")

    os.environ.update(_load_robot_env())
    teleop = TeleopService()
    try:
        teleop.validate()
        require_free_ports(args.port, args.rosbridge_port)
    except RuntimeError as error:
        parser.error(str(error))
    config = load_config()
    config["rosbridge_port"] = args.rosbridge_port
    processes = ProcessManager()
    middleware = ProcessManager()
    if os.environ.get("RMW_IMPLEMENTATION") == "rmw_zenoh_cpp" and not listening(7447):
        router = middleware.start("zenoh", ["ros2", "run", "rmw_zenoh_cpp", "rmw_zenohd"])
        deadline = monotonic() + 8
        while router.running and not listening(7447) and monotonic() < deadline:
            sleep(0.1)
        if not router.running or not listening(7447):
            middleware.stop_all()
            parser.error("Zenoh router could not start. See /tmp/stretch4_nav_webapp_zenoh.log.")
    try:
        app = create_app(config=config, process_manager=processes,
                         robot_link=DashboardLink(processes, config, connected=False))
        robot = Robot(app, teleop)
    except Exception:
        middleware.stop_all()
        raise
    monitor = Monitoring(robot)
    register_monitoring(app, monitor)

    from fastapi import APIRouter
    quips = APIRouter()

    @quips.get("/api/quip-context")
    def quip_context():
        with monitor.lock:
            if (monitor.mode != "patrol" or monitor.phase != "ready" or monitor.stopped
                    or (monitor.patrol2 and monitor.patrol2.pause.is_set())
                    or monitor.patrol_stop.is_set() or not monitor.destination):
                return {"active": False}
        with robot.data_lock:
            if (robot.physical_runstop is not False
                    or monotonic() - robot.odom_at >= 0.5 or robot.quip_position is None):
                return {"active": False}
            x, y = robot.quip_position
        return {"active": True, "x": x, "y": y}

    app.router.routes[:0] = quips.routes
    legacy_lock = AsyncLock()

    @app.middleware("http")
    async def guard_navigation(request, call_next):
        path = request.url.path
        if request.method != "POST" or path == "/api/monitoring/stop":
            return await verify_navigation(request, call_next)
        if path == "/api/robot/runstop":
            try:
                body = await request.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and body.get("engaged") is True:
                return await verify_navigation(request, call_next, engage_runstop=True)
        # Hold across short API mutations so a legacy start or goal submission
        # cannot race with the supervisor claiming the motion stack.
        async with legacy_lock:
            return await verify_navigation(request, call_next)

    async def verify_navigation(request, call_next, engage_runstop=False):
        path = request.url.path
        status = monitor.snapshot()
        if request.method == "POST" and not path.startswith("/api/monitoring"):
            locked = status["phase"] != "idle"
            patrol = status["mode"] == "patrol"
            nav_motion = path in ("/api/navigation/goal", "/api/navigation/dock", "/api/navigation/undock",
                                  "/api/navigation/dock/discover/start")
            lifecycle = path.startswith("/api/modes/") or path in (
                "/api/robot/connection", "/api/robot/home", "/api/robot/stow", "/api/robot/runstop")
            if locked and engage_runstop:
                try:
                    await run_in_threadpool(monitor.stop)
                except HTTPException as error:
                    return JSONResponse({"detail": error.detail}, status_code=error.status_code)
                return JSONResponse({"ok": True, "runstop_engaged": True})
            if locked and patrol and path == "/api/modes/stop":
                try:
                    result = await run_in_threadpool(monitor.stop_navigation)
                    return JSONResponse(result)
                except HTTPException as error:
                    return JSONResponse({"detail": error.detail}, status_code=error.status_code)
            nav_setup = path == "/api/navigation/initial_pose"
            if locked and (lifecycle or (nav_motion and (
                not patrol or status["phase"] != "ready" or status["route_active"]))
                           or (nav_setup and (not patrol or status["route_active"]))
                           or (path.startswith("/api/camera/") and not patrol)):
                return JSONResponse({"detail": "Use Monitoring to change robot control while the supervisor owns the stack."}, status_code=409)
            legacy_start = path in ("/api/modes/navigation/start", "/api/modes/mapping/start",
                                    "/api/robot/home", "/api/robot/stow")
            camera_start = path == "/api/camera/start" and robot.pm.active_mode is None
            if not locked and (legacy_start or camera_start):
                try:
                    await run_in_threadpool(robot.assert_no_external_motion)
                except RuntimeError as error:
                    return JSONResponse({"detail": str(error)}, status_code=409)
        try:
            return await call_next(request)
        except RuntimeError as error:
            if path == "/api/robot/connection":
                return JSONResponse({"detail": str(error)}, status_code=503)
            raise

    # The upstream CORS policy must also wrap responses returned by the guard.
    from starlette.middleware.cors import CORSMiddleware
    cors = next(layer for layer in app.user_middleware if layer.cls is CORSMiddleware)
    app.user_middleware.remove(cors)
    app.user_middleware.insert(0, cors)

    def shutdown():
        try:
            monitor.shutdown()
            if monitor.snapshot()["phase"] == "idle" and processes.active_mode in ("mapping", "navigation"):
                robot.runstop(True)
        except Exception:
            logger.exception("Runstop confirmation failed during shutdown. Use Stretch's physical Runstop.")
        finally:
            try:
                teleop.stop()
            finally:
                try:
                    processes.stop_all()
                finally:
                    try:
                        robot.executor.shutdown()
                        robot.node.destroy_node()
                        robot.context.try_shutdown()
                    finally:
                        middleware.stop_all()

    upstream_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application):
        async with upstream_lifespan(application):
            try:
                yield
            finally:
                await run_in_threadpool(shutdown)

    app.router.lifespan_context = lifespan
    uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False)


if __name__ == "__main__":
    main()
