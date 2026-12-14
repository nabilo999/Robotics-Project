"""Check source attribution and expiry through real Jazzy camera subscriptions."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time

import cv2
import numpy as np
import rclpy
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import CompressedImage

from jazzy_loopback import until
from stretch4_nav_webapp import perception


class CameraFeed(Node):
    def __init__(self):
        super().__init__("dashboard_camera_fixture")
        self.sources = {
            "left_head": 30, "center_head": 90, "right_head": 130,
            "left_gripper": 180, "right_gripper": 225,
        }
        self.feeds = {}
        self.paused = set()
        for source, intensity in self.sources.items():
            topic = perception.SOURCES[source]["color"]
            publisher = self.create_publisher(CompressedImage, topic, qos_profile_sensor_data)
            _, jpeg = cv2.imencode(".jpg", np.full((40, 60, 3), intensity, np.uint8))
            self.feeds[source] = publisher, jpeg.tobytes()
        self.create_timer(0.1, self.publish_frames)

    def publish_frames(self):
        now = self.get_clock().now().to_msg()
        for source, (publisher, data) in self.feeds.items():
            if source not in self.paused:
                message = CompressedImage(format="jpeg", data=data)
                message.header.stamp = now
                publisher.publish(message)


class FixtureDetector:
    cv = cv2
    np = np

    def __init__(self, _model=None, _size=416):
        pass

    def detect(self, image, include_face=True):
        intensity = int(image[10, 10, 0])
        label = "face presence" if include_face else ("person" if intensity > 100 else "chair")
        return [{"label": label, "box": [5, 5, 25, 25], "confidence": 1.0,
                 "fixture_intensity": intensity}]


def main():
    perception.CpuDetectors = FixtureDetector
    os.environ["STRETCH_DETECTOR_WEIGHTS"] = "detector-fixture.onnx"
    os.environ.pop("STRETCH_FACE_YUNET", None)
    rclpy.init()
    node = CameraFeed()
    thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    thread.start()
    with TemporaryDirectory() as root:
        modes = ["navigation"]
        scan = perception.Perception(Path(root), lambda: (modes[0], None))
        scan.start(list(node.sources))
        try:
            def observations():
                return {(item["kind"], item["source"]): (item["label"], item["fixture_intensity"])
                        for item in scan.status()["observations"]}

            expected = {(kind, source): (label, intensity)
                        for source, intensity in node.sources.items()
                        for kind, label in (("face", "face presence"),
                                            ("object", "person" if intensity > 100 else "chair"))}
            until(lambda: observations() == expected, 10)
            switch = time.monotonic()
            modes[0] = "teleoperate"
            until(lambda: observations() == expected, 10)
            print("Mode recovery ms", round(1000*(time.monotonic()-switch)))
            ages = {s: [] for s in node.sources}
            stamps = {}
            deadline = time.monotonic()+3
            while time.monotonic() < deadline:
                for obj in scan.status()["observations"]:
                    s = obj["source"]
                    if obj["kind"] == "object" and obj["stamp"] != stamps.get(s):
                        stamps[s] = obj["stamp"]
                        ages[s].append((time.time()-obj["stamp"])*1000)
                time.sleep(.005)
            for s, samples in ages.items():
                assert len(samples) >= 15, (s,len(samples))
                print(s, len(samples), "frames, median/p95 ms", np.round(np.percentile(samples,[50,95]),1))
            frame = scan.enrollment_frame("left_head")
            assert cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR).shape == (60, 40, 3)
            node.paused.add("center_head")
            remaining = {key: value for key, value in expected.items() if key[1] != "center_head"}
            until(lambda: observations() == remaining, 8)
            restart = time.monotonic()
            node.paused.remove("center_head")
            until(lambda: observations() == expected, 5)
            print("Center feed recovery ms", round(1000*(time.monotonic()-restart)))
            print("Face, person, and chair observations attributed across five ROS camera feeds in Patrol and Teleoperate. The stopped feed expired.")
        finally:
            scan.stop()
            scan.thread.join(timeout=2)
            rclpy.shutdown()
            thread.join(timeout=2)
            node.destroy_node()


if __name__ == "__main__":
    main()
