#!/usr/bin/env python3
"""Read raw left-LiDAR frames directly in Python, without ROS or movement."""
import argparse


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frames", type=int, default=20, help="Number of frames to print")
    args = parser.parse_args()
    if args.frames <= 0:
        parser.error("--frames must be positive")
    from stretch4_pyhesai_wrapper import stream_lidar_left

    print("Opening left LiDAR. Stop other LiDAR readers first. Ctrl+C to exit.")
    print("Raw sensor coordinates are NOT the robot's forward/left coordinates.")
    stream = stream_lidar_left()
    try:
        count = 0
        for frame in stream:
            if frame is None:
                continue
            count += 1
            print(f"Frame {count}: shape={frame.points.shape}, timestamp={frame.timestamp}")
            if count >= args.frames:
                break
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nLiDAR reader stopped. No movement was requested.")
