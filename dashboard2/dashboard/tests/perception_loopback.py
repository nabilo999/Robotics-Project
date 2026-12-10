"""Check source attribution and expiry through real Jazzy camera subscriptions."""

from pathlib import Path
from tempfile import TemporaryDirectory
import threading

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
        return [{"label": str(intensity), "box": [5, 5, 25, 25], "confidence": 1.0}]


def main():
    perception.CpuDetectors = FixtureDetector
    rclpy.init()
    node = CameraFeed()
    thread = threading.Thread(target=rclpy.spin, args=(node,), daemon=True)
    thread.start()
    with TemporaryDirectory() as root:
        scan = perception.Perception(Path(root), lambda: ("navigation", None))
        scan.start(list(node.sources))
        try:
            def observations():
                return {item["source"]: int(item["label"]) for item in scan.status()["observations"]}

            until(lambda: observations() == node.sources, 10)
            frame = scan.enrollment_frame("left_head")
            assert cv2.imdecode(np.frombuffer(frame, np.uint8), cv2.IMREAD_COLOR).shape == (60, 40, 3)
            node.paused.add("center_head")
            remaining = {source: value for source, value in node.sources.items() if source != "center_head"}
            until(lambda: observations() == remaining, 8)
            print("Five compressed feeds attributed correctly; center expired while the other four remained current.")
        finally:
            scan.stop()
            scan.thread.join(timeout=2)
            rclpy.shutdown()
            thread.join(timeout=2)
            node.destroy_node()


if __name__ == "__main__":
    main()
