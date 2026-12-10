"""Stationary, bounded wrist-camera sweep for the Auto Map motion owner."""

import ast
from collections import deque
import math
import time

from .automation import MotionUnconfirmed
from .perception import SOURCES

LIFT = "lift_joint"
YAW = "wrist_yaw_joint"
ARM_SEGMENTS = ("arm_l1_joint", "arm_l2_joint", "arm_l3_joint", "arm_l4_joint")
JOG_SPEED = {LIFT: 0.035, YAW: 0.18}
POSITION_TOLERANCE = {LIFT: 0.005, YAW: 0.035}
STILL_SPEED = {LIFT: 0.008, YAW: 0.035}
MAX_CAPTURES = 24


def wait(pending, duration):
    deadline = time.monotonic() + duration
    while not pending.done() and time.monotonic() < deadline:
        time.sleep(0.02)
    if not pending.done():
        raise TimeoutError("The arm action did not respond.")
    return pending.result()


def soft_limits(value):
    if len(value) > 512:
        return None
    try:
        bounds = ast.literal_eval(value)
        if isinstance(bounds, dict):
            bounds = bounds["current"] if "current" in bounds else [bounds["neg"], bounds["pos"]]
        low, high = bounds
        if all(type(item) in {float, int} and math.isfinite(item) for item in (low, high)) and low < high:
            return low, high
    except (ValueError, TypeError, SyntaxError, KeyError):
        pass
    return None


class ArmScan:
    def __init__(self, node, directory, valid_stamp, base_state, clearance, interlock):
        from control_msgs.action import FollowJointTrajectory
        from diagnostic_msgs.msg import DiagnosticArray
        from rclpy.action import ActionClient
        from rclpy.qos import qos_profile_sensor_data
        from sensor_msgs.msg import CompressedImage, JointState

        self.node, self.directory = node, directory
        self.valid_stamp, self.base_state = valid_stamp, base_state
        self.clearance, self.interlock = clearance, interlock
        self.goal_type = FollowJointTrajectory
        self.client = ActionClient(node, FollowJointTrajectory, "/follow_joint_trajectory")
        self.subscriptions = [
            node.create_subscription(JointState, "/joint_states", self._joints, qos_profile_sensor_data),
            node.create_subscription(DiagnosticArray, "/joint_states_diagnostics", self._diagnostics, qos_profile_sensor_data),
        ] + [node.create_subscription(CompressedImage, SOURCES[source]["color"], self._frame, qos_profile_sensor_data)
             for source in ("left_gripper", "right_gripper")]
        self.joints = (0.0, {}, {})
        self.diagnostics = (0.0, {}, {}, {})
        self.frame = (0.0, b"")
        self.state = "ready"
        self.start_pose = None
        self.last_view = None
        self.reference = None
        self.stowed = None
        self.points = deque()
        self.current = self.pending = self.handle = self.result = None
        self.base_allowed = True
        self.images = 0
        self.cycles = 0

    def _joints(self, msg):
        if self.valid_stamp(msg.header, 0.6):
            self.joints = time.monotonic(), dict(zip(msg.name, msg.position)), dict(zip(msg.name, msg.velocity))

    def _diagnostics(self, msg):
        if self.valid_stamp(msg.header, 0.8):
            items = {entry.name: {value.key: value.value for value in entry.values} for entry in msg.status}
            limits = {joint: soft_limits(items.get("soft_motion_limits", {}).get(joint, "")) for joint in JOG_SPEED}
            self.diagnostics = time.monotonic(), limits, items.get("is_homed", {}), items.get("in_collision", {})

    def _frame(self, msg):
        if self.valid_stamp(msg.header, 0.6) and 4 <= len(msg.data) <= 2_500_000 and msg.data[:2].tobytes() == b"\xff\xd8":
            self.frame = time.monotonic(), msg.data.tobytes()

    def status(self):
        return {"state": self.state, "images": self.images, "completed_sweeps": self.cycles}

    def _stationary(self):
        now = time.monotonic()
        stamp, positions, rates = self.joints
        if stamp < now - 0.5:
            return False
        return all(math.isfinite(positions.get(joint, math.nan)) and
                   abs(rates.get(joint, math.inf)) <= STILL_SPEED[joint] for joint in JOG_SPEED)

    def _at(self, positions):
        _, actual, _ = self.joints
        return self._stationary() and all(
            abs(actual[joint] - target) <= POSITION_TOLERANCE[joint] for joint, target in positions.items())

    def _ready(self):
        now = time.monotonic()
        odom_at, speed, yaw_rate = self.base_state()
        if now - odom_at > 0.5 or speed >= 0.015 or abs(yaw_rate) >= 0.03:
            return "Waiting for stopped base odometry."
        gap = self.clearance()
        if gap is None or gap < 0.50:
            return "Arm scan needs fresh LiDAR and 0.50 m of clear space around the base."
        sample_time, limits, homed, collision = self.diagnostics
        if now - sample_time > 0.8 or not all(limits.values()) or any(homed.get(joint) != "True" for joint in JOG_SPEED):
            return "Waiting for the arm driver's homing and soft-limit data."
        for joint in JOG_SPEED:
            try:
                flags = ast.literal_eval(collision.get(joint, "")[:120])
                if any(flags[k] not in (False, 0) for k in ("pos", "neg")):
                    return "The arm driver reports possible contact."
            except (ValueError, TypeError, SyntaxError, KeyError):
                return "Waiting for the arm driver's collision status."
        _, positions, _ = self.joints
        extension = positions.get("arm_joint")
        if extension is None:
            extension = sum(positions.get(joint, math.nan) for joint in ARM_SEGMENTS)
        if not math.isfinite(extension) or abs(extension) > 0.08:
            return "Retract and stow the arm before scanning."
        return None

    def _plan(self, pose):
        if self.stowed is None:
            self.stowed = {joint: self.joints[1][joint] for joint in JOG_SPEED}
        self.reference = self.stowed
        lift, wrist = self.reference[LIFT], self.reference[YAW]
        l_low, l_high = self.diagnostics[1][LIFT]
        y_low, y_high = self.diagnostics[1][YAW]
        if not (l_low <= lift and lift + 0.03 <= l_high - 0.005 and y_low <= wrist <= y_high):
            raise RuntimeError("The stowed pose leaves too little lift or wrist travel for a scan.")
        views = [value for value in (min(y_high - 0.025, wrist + 0.16), max(y_low + 0.025, wrist - 0.16))
                 if abs(value - wrist) >= 0.075 and y_low + 0.01 <= value <= y_high - 0.01]
        if not views:
            raise RuntimeError("The stowed pose leaves too little wrist travel for a scan.")
        self.points.extend(({LIFT: lift + (0.03 if index == 0 else 0.015), YAW: view}, True)
                           for index, view in enumerate(views))
        self.points.append((self.reference, False))
        self.start_pose = pose

    def _submit(self, target):
        from trajectory_msgs.msg import JointTrajectoryPoint
        from builtin_interfaces.msg import Duration

        for joint, value in target.items():
            low, high = self.diagnostics[1][joint]
            if not low <= value <= high:
                raise RuntimeError("The current joint limits do not allow the next scan pose.")
        goal = self.goal_type.Goal()
        goal.trajectory.joint_names = [joint for joint, value in target.items()
                                       if abs(value - self.joints[1][joint]) > POSITION_TOLERANCE[joint]]
        if not goal.trajectory.joint_names:
            self.result = None
            return
        goal.trajectory.points = [JointTrajectoryPoint(
            positions=[target[joint] for joint in goal.trajectory.joint_names],
            velocities=[JOG_SPEED[joint] for joint in goal.trajectory.joint_names],
            time_from_start=Duration(sec=3))]
        self.pending = self.client.send_goal_async(goal)
        try:
            self.handle = wait(self.pending, 1.5)
        except TimeoutError as exc:
            def cancel_late(future):
                handle = future.result()
                if handle and handle.accepted:
                    handle.cancel_goal_async()
            self.pending.add_done_callback(cancel_late)
            raise MotionUnconfirmed("Arm action acceptance was unconfirmed.") from exc
        self.pending = None
        if not self.handle or not self.handle.accepted:
            self.handle = None
            raise RuntimeError("The arm driver rejected the scan pose.")
        self.result = self.handle.get_result_async()

    def step(self, pose):
        """Return True while the wrist owns the stationary scan window."""
        if pose is None:
            raise RuntimeError("Auto Map localization was lost.")
        now = time.monotonic()
        if self.base_allowed:
            if self.images >= MAX_CAPTURES or (self.last_view and math.dist(self.last_view, pose) < 0.55):
                return False
            self.base_allowed = False
            self.state = "waiting for scan readiness"
            self.ready_until = now + 30.0
            self.still_since = None
        issue = self.interlock() or self._ready()
        if issue:
            self.still_since = None
            if self.current or self.reference or now >= self.ready_until:
                raise RuntimeError(issue)
            return True
        if self.state == "interrupted":
            self.points.clear()
            if self.reference is not None:
                self.points.append((self.reference, False))
            self.state = "returning arm"
            self.ready_until = now + 5
        if self.reference is None and self.state != "returning arm":
            if not (self._stationary() and self.client.server_is_ready() and now - self.frame[0] < 1.5):
                self.still_since = None
                if now >= self.ready_until:
                    raise RuntimeError("No current wrist video, joint telemetry, or trajectory server.")
                return True
            self.still_since = self.still_since if self.still_since is not None else now
            if now - self.still_since < 0.25:
                return True
            self._plan(pose)
        if self.current is None:
            if not self.points:
                if self.reference is not None and not self._at(self.reference):
                    raise RuntimeError("The arm has not returned to its stowed pose.")
                restoring = self.state == "returning arm"
                if not restoring:
                    self.cycles += 1
                    self.last_view = self.start_pose or pose
                self.reference = None
                self.base_allowed = True
                self.state = "restored" if restoring else "complete"
                return restoring
            self.current = self.points.popleft()
            self.still_since = None
            self.pose_until = now + 8.0
            if self.state != "returning arm":
                self.state = "scanning"
            self._submit(self.current[0])
            return True
        target, capture = self.current
        if now >= self.pose_until:
            raise RuntimeError("The arm did not settle or the gripper camera stopped responding.")
        if self.result is not None and self.result.done():
            result = self.result.result()
            if result.status != 4 or result.result.error_code != 0:
                raise RuntimeError("The driver interrupted the arm scan trajectory.")
            self.handle = self.result = None
        if self.result is not None or not self._at(target):
            self.still_since = None
            return True
        self.still_since = now if self.still_since is None else self.still_since
        if now - self.still_since < 0.30:
            return True
        if capture and self.images < MAX_CAPTURES:
            frame_at, data = self.frame
            if frame_at <= self.still_since or now - frame_at >= 0.8:
                return True
            (self.directory / f"scan-{self.images + 1:03d}.jpg").write_bytes(data)
            self.images += 1
        self.current = None
        return True

    def stop(self):
        if self.state == "waiting for scan readiness" and self.reference is None:
            self.state = "interrupted"
            return
        if self.base_allowed:
            return
        if self.pending is not None:
            if not self.pending.done():
                raise MotionUnconfirmed("Arm action acceptance remains unconfirmed.")
            self.handle = self.pending.result()
            self.result = self.handle.get_result_async() if self.handle and self.handle.accepted else None
            self.pending = None
        if self.result is not None and not self.result.done():
            self.handle.cancel_goal_async()
            try:
                wait(self.result, 1.5)
            except TimeoutError as exc:
                raise MotionUnconfirmed("Arm trajectory cancellation was unconfirmed.") from exc
        if self.reference is not None:
            started, stable = time.monotonic(), None
            while time.monotonic() - started < 1.6:
                now = time.monotonic()
                if self.joints[0] > started and self._stationary():
                    stable = now if stable is None else stable
                    if now - stable >= 0.25:
                        break
                else:
                    stable = None
                time.sleep(0.04)
            else:
                raise MotionUnconfirmed("Joint telemetry did not confirm a stationary arm.")
        self.current = self.handle = self.result = None
        self.state = "interrupted"
        self.ready_until = time.monotonic() + 30.0

    def save_captures(self, map_directory):
        from shutil import copytree

        if self.images:
            copytree(self.directory, map_directory / "arm-scan")
        return self.images

    def close(self):
        for subscription in self.subscriptions:
            self.node.destroy_subscription(subscription)
        self.client.destroy()
