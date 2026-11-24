#!/usr/bin/env python3
"""Read Stretch 4 status without issuing any movement commands."""
import argparse
from pprint import pprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Print the full status dictionary")
    args = parser.parse_args()
    from stretch4_body.robot.robot_client import RobotClient

    robot = RobotClient()
    try:
        if not robot.startup():
            raise RuntimeError("Cannot connect. Check stretch_body_server --status and the Ubuntu user.")
        robot.pull_status()
        print("Connected. No movement requested.")
        print("Homed:", robot.is_homed())
        if args.full:
            pprint(robot.status)
        else:
            print("Available status sections:", ", ".join(robot.status))
            for name in ("power_periph", "omnibase", "lift", "arm"):
                print(f"\n{name}:")
                pprint(robot.status.get(name, "Not reported by this version"))
    finally:
        robot.stop()  # Disconnects the client; not a physical motion-stop command.


if __name__ == "__main__":
    main()
