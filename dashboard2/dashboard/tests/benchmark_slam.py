"""Measure detector CPU on labeled frames while Jazzy SLAM updates a simulated map."""

import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

import rclpy
from nav_msgs.msg import OccupancyGrid
from rclpy.qos import DurabilityPolicy, QoSProfile
import yaml

from jazzy_loopback import KinematicBase, until


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--repeat", type=int, default=18)
    args = parser.parse_args()
    rclpy.init()
    base = KinematicBase(slam=True)
    latch = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
    grids = []
    base.create_subscription(OccupancyGrid, "/map", lambda msg: grids.append(msg.header.stamp), latch)
    base.velocity = lambda msg: None

    def simulate_translation():
        if base.x < 1.0:
            base.x += 0.04
        else:
            base.y = base.y - 0.04 if base.y > -0.9 else 0.0

    base.create_timer(0.18, simulate_translation)
    worker = threading.Thread(target=rclpy.spin, args=(base,), daemon=True)
    worker.start()
    with tempfile.TemporaryDirectory() as directory:
        config = Path(directory) / "slam.yaml"
        config.write_text(yaml.safe_dump({"slam_toolbox": {"ros__parameters": {
            "mode": "mapping", "odom_frame": "odom", "base_frame": "base_link", "map_frame": "map",
            "scan_topic": "/scan_filtered", "map_update_interval": 1.0,
            "minimum_travel_distance": 0.07, "minimum_travel_heading": 0.15,
        }}}))
        log = Path(directory) / "slam.log"
        with log.open("w+") as output:
            process = subprocess.Popen(["ros2", "launch", "slam_toolbox", "online_async_launch.py",
                                        f"slam_params_file:={config}", "use_sim_time:=false"],
                                       stdout=output, stderr=subprocess.STDOUT)
            try:
                until(lambda: len(grids) >= 2, 25)
                before = len(grids)
                subprocess.run([sys.executable, str(Path(__file__).with_name("benchmark_perception.py")),
                                args.manifest, "--setting", "simulated-mapping", "--repeat", str(args.repeat)], check=True)
                assert len(grids) > before
                print(f"SLAM published {len(grids) - before} map updates during the benchmark.", flush=True)
            except Exception:
                output.seek(0)
                print(output.read()[-7000:])
                raise
            finally:
                process.terminate()
                process.wait(timeout=15)
                rclpy.shutdown()
                worker.join(2)
                base.destroy_node()


if __name__ == "__main__":
    main()
