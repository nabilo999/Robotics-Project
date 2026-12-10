"""Kinematic arm and sensor fixture for the Docker Auto Map test."""

import math
import time

from control_msgs.action import FollowJointTrajectory
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import Twist
from rclpy.action import ActionServer, CancelResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage, JointState

from stretch4_nav_webapp.arm_scan import ARM_SEGMENTS, LIFT, YAW
from stretch4_nav_webapp.perception import SOURCES


class SimulatedArm(Node):
    def __init__(self):
        super().__init__("dashboard_arm_fixture")
        self.start = {LIFT: 0.45, YAW: 0.50, **dict.fromkeys(ARM_SEGMENTS, 0.0)}
        self.positions = dict(self.start)
        self.rates = dict.fromkeys(self.start, 0.0)
        self.commands = []
        self.active = False
        self.cancelled = 0
        self.velocity_conflicts = []
        self.arm_status = self.create_publisher(JointState, "/joint_states", qos_profile_sensor_data)
        self.diagnostics = self.create_publisher(DiagnosticArray, "/joint_states_diagnostics", qos_profile_sensor_data)
        self.camera = self.create_publisher(CompressedImage, SOURCES["left_gripper"]["color"], qos_profile_sensor_data)
        self.create_subscription(Twist, "/cmd_vel", self.base_command, qos_profile_sensor_data)
        self.create_timer(0.055, self.publish)
        self.server = ActionServer(self, FollowJointTrajectory, "/follow_joint_trajectory",
                                   execute_callback=self.execute,
                                   cancel_callback=lambda _: CancelResponse.ACCEPT,
                                   callback_group=ReentrantCallbackGroup())

    def base_command(self, msg):
        if self.active and any(abs(value) > 0.001 for value in (msg.linear.x, msg.linear.y, msg.angular.z)):
            self.velocity_conflicts.append(msg)

    def publish(self):
        stamp = self.get_clock().now().to_msg()
        msg = JointState(name=list(self.positions), position=list(self.positions.values()),
                         velocity=list(self.rates.values()))
        msg.header.stamp = stamp
        self.arm_status.publish(msg)
        info = DiagnosticArray(status=[
            DiagnosticStatus(name="soft_motion_limits", values=[
                KeyValue(key=LIFT, value="{'current': [0.1, 0.9], 'hard': [0.0, 1.0]}"),
                KeyValue(key=YAW, value="[-1.5, 1.5]")]),
            DiagnosticStatus(name="is_homed", values=[KeyValue(key=joint, value="True") for joint in (LIFT, YAW)]),
            DiagnosticStatus(name="in_collision", values=[
                KeyValue(key=joint, value="{'pos': False, 'neg': False}") for joint in (LIFT, YAW)]),
        ])
        info.header.stamp = stamp
        self.diagnostics.publish(info)
        # A decodable synthetic JPEG for snapshot storage; no real camera is used.
        frame = CompressedImage(format="jpeg", data=self.jpeg)
        frame.header.stamp = stamp
        self.camera.publish(frame)

    @property
    def jpeg(self):
        if not hasattr(self, "_jpeg"):
            from io import BytesIO
            from PIL import Image

            data = BytesIO()
            Image.new("RGB", (8, 8), "blue").save(data, format="JPEG")
            self._jpeg = data.getvalue()
        return self._jpeg

    def execute(self, goal):
        points = goal.request.trajectory
        targets = dict(zip(points.joint_names, points.points[0].positions))
        assert set(targets) <= {LIFT, YAW}
        assert all(abs(target - self.start[joint]) <= (0.031 if joint == LIFT else 0.161)
                   for joint, target in targets.items())
        self.commands.append(targets)
        self.active = True
        starting = {joint: self.positions[joint] for joint in targets}
        try:
            for step in range(1, 13):
                if goal.is_cancel_requested:
                    self.cancelled += 1
                    goal.canceled()
                    return FollowJointTrajectory.Result()
                for joint, target in targets.items():
                    difference = target - starting[joint]
                    self.rates[joint] = math.copysign(0.08, difference)
                    self.positions[joint] = starting[joint] + difference * step / 12
                time.sleep(0.045)
            goal.succeed()
            return FollowJointTrajectory.Result()
        finally:
            self.rates = dict.fromkeys(self.rates, 0.0)
            self.active = False
