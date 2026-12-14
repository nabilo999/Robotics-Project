"""Exercise the persisted patrol map through real ROS scans and timestamped TF."""

import math
import os
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
from threading import RLock, Thread
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor

from jazzy_loopback import KinematicBase, until
from stretch4_nav_webapp.automation_ros import RosAutomation
from stretch4_nav_webapp.maps_api import list_maps, load_layer, load_locations, save_layer
from stretch4_nav_webapp.patrol_mapping import PatrolMap


class PatrolFixture(KinematicBase):
    def laser(self):
        # In the initial map the wall starts at x=1.50. The new return surface
        # remains next to it, while the test cart keeps changing positions.
        original = self.static
        self.static = (1.40, -0.4, 2.15, 0.4)
        y = 0.70 + 0.24 * math.sin(time.monotonic() * 4)
        self.dynamic = (0.83, y, 0.98, y + 0.17)
        try:
            super().laser()
        finally:
            self.static = original


def image_pixels():
    def block(x, y):
        return 1.50 <= x <= 2.15 and -0.4 <= y <= 0.4

    return [0 if row in {0, 79} or col in {0, 139} or block(col * 0.05 - 1.975, 1.975 - row * 0.05)
            else 254 for row in range(80) for col in range(140)]


def verify_legacy(source, root):
    # Use a folder directly from main, including its untouched masks and spots.
    copytree(source, root / "dashboard1")
    previous = {file.name: file.read_bytes() for file in source.iterdir() if file.is_file()}
    entries = list_maps(root)
    assert any(item["name"] == "dashboard1" and not item["needs_setup"] for item in entries), entries
    original = load_layer(root, "dashboard1", "occupancy")
    assert len(original["pixels"]) == original["width"] * original["height"]
    for name in ("keepout", "speed", "semantic"):
        sidecar = load_layer(root, "dashboard1", name)
        assert (sidecar["width"], sidecar["height"]) == (original["width"], original["height"])
    assert isinstance(load_locations(root, "dashboard1"), list)
    for name, content in previous.items():
        assert (root / "dashboard1" / name).read_bytes() == content, name
    print("Dashboard 1 occupancy, keepout, speed, rooms and checkpoints loaded from main.", flush=True)


def main():
    rclpy.init()
    base = PatrolFixture()
    base.x, base.y = 0.30, -0.42
    executor = SingleThreadedExecutor()
    executor.add_node(base)
    thread = Thread(target=executor.spin, daemon=True)
    thread.start()

    teleoperate = os.environ.get("TEST_TELEOPERATE") == "1"
    robot = RosAutomation({}, lambda: None if teleoperate else "navigation", lambda: True)
    robot.start()
    with TemporaryDirectory() as directory:
        root = Path(directory)
        if len(sys.argv) > 1:
            verify_legacy(Path(sys.argv[1]), root)
        pixels = image_pixels()
        save_layer(root, "lab", "occupancy", width=140, height=80, pixels=pixels,
                   meta={"resolution": 0.05, "origin": [-2.0, -2.0, 0.0]})
        path = root / "lab" / "map.pgm"
        metadata = (root / "lab" / "map.yaml").read_bytes()
        original = path.read_bytes()
        sample = lambda: robot.patrol_sample(teleoperate=teleoperate)
        mapper = PatrolMap(root, sample, RLock())
        try:
            until(lambda: sample() is not None, 15)
            assert mapper.start("lab")
            time.sleep(1.6)
            mapper.finish(False)
            mapper.thread.join(5)
            assert mapper.status["state"] == "discarded"
            assert path.read_bytes() == original

            for visit in range(2):
                base.x, base.y = 0.30, -0.42
                assert mapper.start("lab")
                time.sleep(2.2)
                base.x, base.y = 0.30, 0.22
                time.sleep(4.4)
                mapper.finish(True)
                mapper.thread.join(5)
                assert not mapper.thread.is_alive()
                assert mapper.status["scans"] >= 5, mapper.status
                if visit == 0:
                    assert path.read_bytes() == original and mapper.status["pending"] > 0, mapper.status
                else:
                    assert mapper.status["state"] == "saved" and mapper.status["marked"] >= 3, mapper.status

            updated = load_layer(root, "lab", "occupancy")["pixels"]
            changed = [((i % 140) * 0.05 - 1.975, 1.975 - (i // 140) * 0.05)
                       for i, (before, after) in enumerate(zip(pixels, updated)) if before != after]
            assert changed and all(1.34 < x < 1.49 and -0.51 < y < 0.51 for x, y in changed), changed
            assert (root / "lab" / "map.yaml").read_bytes() == metadata
            assert (root / "lab" / "map.before-patrol.pgm").read_bytes() == original
            print(f"Patrol update saved {len(changed)} repeated structural returns; moving cart and cancelled run were excluded.", flush=True)
        finally:
            mapper.finish(False)
            if mapper.thread:
                mapper.thread.join(4)
            robot.close()
            executor.shutdown(timeout_sec=2)
            thread.join(2)
            base.destroy_node()
            rclpy.shutdown()


if __name__ == "__main__":
    main()
