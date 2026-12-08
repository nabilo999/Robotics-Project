"""Check Auto Map using real planning, velocity gating, filters and map saving."""

from pathlib import Path
import os
import subprocess
import tempfile
import threading
import time

import rclpy
from rclpy.executors import SingleThreadedExecutor
import yaml

from jazzy_loopback import KinematicBase, nav_params, until
from stretch4_nav_webapp import automation_ros
from stretch4_nav_webapp.automation import Automation
from stretch4_nav_webapp.clearance import Clearance
from stretch4_nav_webapp.exploration import write_mask
from stretch4_nav_webapp.maps_api import load_layer, save_map_from_slam


def main():
    rclpy.init()
    base = KinematicBase()
    base.unexplored_from_x = 1.45
    base_exec = SingleThreadedExecutor()
    base_exec.add_node(base)
    base_thread = threading.Thread(target=base_exec.spin, daemon=True)
    base_thread.start()
    mode = ["auto_mapping"]
    robot = automation_ros.RosAutomation({}, lambda: mode[0], lambda: True)
    custom_clearance = os.environ.get("JAZZY_CLEARANCE_ONLY") == "1"
    if custom_clearance:
        robot.clearance = Clearance(enabled=True, person_m=0.40, robot_m=0.45)
    robot.bounds, robot.keepouts = (-0.85, -1.7, 3.0, 1.7), [(0.75, 0.60, 1.35, 1.35)]
    robot.start()
    robot.attach_auto_gate()
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        mask = write_mask(workspace, robot.bounds, robot.keepouts)
        params = workspace / "params.yaml"
        nav_params(params)
        live = yaml.safe_load(params.read_text())
        auto = yaml.safe_load((Path(automation_ros.__file__).parent / "config/auto_mapping.yaml").read_text())
        live["collision_monitor"]["ros__parameters"].update(auto["collision_monitor"]["ros__parameters"])
        for name, layer in (("local_costmap", "voxel_layer"), ("global_costmap", "obstacle_layer")):
            overrides = auto[name][name]["ros__parameters"]
            target = live[name][name]["ros__parameters"]
            target["filters"] = overrides["filters"]
            target["auto_keepout"] = overrides["auto_keepout"]
            target[layer]["scan"].update(overrides[layer]["scan"])
        params.write_text(yaml.safe_dump(live))

        saved = workspace / "maps"
        automation = Automation(robot, lambda name: save_map_from_slam(saved, name),
                                lambda: mode.__setitem__(0, None))
        with (workspace / "nav.log").open("w+") as log:
            process = subprocess.Popen(["ros2", "launch", str(Path(__file__).with_name("auto_mapping_fixture.launch.py")),
                                        f"params:={params}", f"mask:={mask}"],
                                       stdout=log, stderr=subprocess.STDOUT)
            try:
                until(lambda: robot.issue("auto") is None, 35)
                automation.start_auto("one-room", 14, lambda: None)
                until(lambda: automation.status().get("goal", {}).get("state") == "accepted"
                      if automation.status().get("goal") else False, 10)
                until(lambda: abs(base.odom_speed) > 0.025, 7)
                if custom_clearance:
                    base.dynamic = (base.x + 0.63, base.y - 0.22, base.x + 0.8, base.y + 0.22)
                    until(lambda: automation.status()["state"] == "paused", 8)
                    stopped = automation.status()
                    assert "Requested gap 0.45 m" in stopped["reason"], stopped
                    assert stopped["goal"]["stop_confirmed"], stopped
                    assert abs(base.odom_speed) < 0.015
                    assert automation.stop_save()["state"] == "saved"
                    print("Custom clearance paused Auto Map with stopped odometry and a partial map.")
                    return
                paused = automation.pause(2.0)
                assert paused["state"] == "paused" and paused["goal"]["stop_confirmed"]
                time.sleep(2.1)
                assert automation.status()["remaining_seconds"] == paused["remaining_seconds"]
                assert abs(base.odom_speed) < 0.015
                automation.resume()
                until(lambda: automation.status()["state"] in {"saved", "save_failed", "stop_unconfirmed"}, 35)
                result = automation.status()
                assert result["state"] == "saved", result
                layer = load_layer(saved, "one-room", "occupancy")
                assert layer["width"] == 140 and layer["height"] == 80
                print(f"Auto Map drove, paused with confirmed stop, resumed explicitly and saved ({result['reason']})")
                print("The saved occupancy map reopened through the production map loader.")
            except Exception:
                print("AUTO READINESS:", robot.issue("auto"), flush=True)
                print("AUTO STATUS:", automation.status(), flush=True)
                log.seek(0)
                print(log.read()[-9000:], flush=True)
                raise
            finally:
                automation.closed.set()
                if automation.worker:
                    automation.worker.join(6)
                robot.close()
                process.terminate()
                process.wait(timeout=20)
                base_exec.shutdown(timeout_sec=2)
                base_thread.join(timeout=2)
                rclpy.shutdown()
                base.destroy_node()


if __name__ == "__main__":
    main()
