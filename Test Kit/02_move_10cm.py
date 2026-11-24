#!/usr/bin/env python3
"""Request one 10 cm forward move, at at most 5 cm/s. Requires --execute."""
import argparse
import math


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true", help="Actually move the physical robot")
    args = parser.parse_args()
    if not args.execute:
        print("Preview only: move forward 0.10 m at <= 0.05 m/s, then stop.")
        print("Clear the floor, stow the robot, stop other controllers, then add --execute.")
        return

    from stretch4_body.robot.robot_client import RobotClient
    robot = RobotClient()
    connected = False
    try:
        if not robot.startup():
            raise RuntimeError("Cannot connect to the body server.")
        connected = True
        robot.pull_status()
        if not robot.is_homed():
            raise RuntimeError("Robot is not homed. Run stretch_robot_home first.")
        if robot.status.get("power_periph", {}).get("runstop_event") != False:
            raise RuntimeError("Runstop is active or its status is unavailable.")
        start = robot.status["omnibase"]
        x0, y0 = float(start["x"]), float(start["y"])
        if not all(math.isfinite(v) for v in (x0, y0)):
            raise RuntimeError("Invalid base odometry.")
        print("MOVING forward 10 cm. Keep the physical runstop within reach.")
        robot.base.translate_by(x_m=0.10, y_m=0.0, v_m=0.05, a_m=0.10)
        robot.push_command()
        robot.wait_on_motion_finish(["omnibase"], timeout=10.0)
        robot.pull_status()
        end = robot.status["omnibase"]
        distance = math.hypot(float(end["x"]) - x0, float(end["y"]) - y0)
        print(f"Odometry displacement: {distance:.3f} m (requested 0.100 m).")
        if not math.isfinite(distance) or not 0.08 <= distance <= 0.12:
            raise RuntimeError("Move did not finish near the requested distance; inspect the robot and logs.")
    finally:
        try:
            if connected:
                robot.base.hard_stop()
                robot.push_command()
        finally:
            robot.stop()


if __name__ == "__main__":
    main()
