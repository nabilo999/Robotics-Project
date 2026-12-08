#!/usr/bin/env python3
"""Python ROS 2 wall test: monitor by default; --execute enables slow motion.

Requires filtered LaserScan in base_footprint, wheel odometry, and the Stretch
driver in navigation mode. See COMMANDS.md before using on a physical robot.
"""
import argparse
import math
import time

from wall_logic import front_clearance, sample_is_fresh
from tf2_ros import Buffer, TransformListener, TransformException
from rclpy.time import Time

def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--front-extent", type=float, required=True,
                        help="Measured base_footprint origin to foremost stowed robot point, meters")
    parser.add_argument("--half-width", type=float, required=True,
                        help="Measured maximum lateral extent from that origin, meters")
    parser.add_argument("--stop-distance", type=float, default=0.40)
    parser.add_argument("--scan-topic", default="/scan_filtered")
    parser.add_argument("--odom-topic", default="/wheel_odom")
    parser.add_argument("--cmd-topic", default="/cmd_vel")
    args = parser.parse_args()
    for name in ("front_extent", "half_width", "stop_distance"):
        value = getattr(args, name)
        if not math.isfinite(value) or value <= 0:
            parser.error(f"--{name.replace('_', '-')} must be finite and positive")
    if args.stop_distance < 0.40:
        parser.error("This test does not permit less than 0.40 m requested clearance")
    return args


def main():
    args = arguments()
    # Lazy imports allow --help and pure logic tests on Windows without ROS.
    import rclpy
    from rclpy.node import Node
    from rclpy.qos import QoSProfile, DurabilityPolicy, qos_profile_sensor_data
    from rclpy.signals import SignalHandlerOptions
    from geometry_msgs.msg import Twist
    from nav_msgs.msg import Odometry
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import Bool, String

    rclpy.init(signal_handler_options=SignalHandlerOptions.NO)
    node = Node("stretch_test_kit_wall")
    tf_buffer = Buffer()
    tf_listener = TransformListener(tf_buffer, node)
    samples, states = {}, {}
    subscriptions = []
    pub = None
    driving = False
    previous_xy = None
    distance = 0.0
    exit_code = 1

    def receive(name, message):
        samples[name] = (message, time.monotonic())

    def stamp(message):
        return message.header.stamp.sec + message.header.stamp.nanosec * 1e-9

    def publish_speed(speed):
        if pub is not None:
            command = Twist()  # All other linear/angular components remain zero.
            command.linear.x = speed
            pub.publish(command)

    try:
        subscriptions.append(node.create_subscription(
            LaserScan, args.scan_topic, lambda m: receive("scan", m), qos_profile_sensor_data))
        subscriptions.append(node.create_subscription(
            Odometry, args.odom_topic, lambda m: receive("odom", m), qos_profile_sensor_data))
        state_qos = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL)
        for topic, message_type, name in (
            ("/is_homed", Bool, "homed"),
            ("/is_runstopped", Bool, "runstopped"),
            ("/mode", String, "mode"),
        ):
            subscriptions.append(node.create_subscription(
                message_type, topic, lambda m, key=name: states.update({key: m.data}), state_qos))
        if args.execute:
            pub = node.create_publisher(Twist, args.cmd_topic, 1)
        print("EXECUTE: motion enabled" if args.execute else "MONITOR: no command publisher; no motion requested")
        print("Speed limit 0.05 m/s; maximum path 0.75 m; maximum driving time 20 s.")
        print("Stops at requested clearance + 0.10 m buffer; does not automatically resume.")
        waiting_since = time.monotonic()
        drive_started = None
        last_print = 0.0
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.05)
            now = time.monotonic()
            now_ros = node.get_clock().now().nanoseconds * 1e-9
            reason = None
            clearance = None
            try:
                for name in ("scan", "odom"):
                    if name not in samples:
                        raise ValueError(f"Waiting for {name}")
                    message, received = samples[name]
                    if not sample_is_fresh(received, stamp(message), now, now_ros):
                        raise ValueError(f"{name} data is stale or has an invalid timestamp")
                scan = samples["scan"][0]
                if scan.header.frame_id != "base_footprint":
                    try:
                        transform = tf_buffer.lookup_transform(
                            "base_footprint",
                            scan.header.frame_id,
                            Time.from_msg(scan.header.stamp)
                        )
                    except TransformException as error:
                        raise ValueError(f"TF unavailable: {error}")

                    t = transform.transform.translation
                    q = transform.transform.rotation

                    values = (t.x, t.y, t.z, q.x, q.y, q.z, q.w)

                    if not all(math.isfinite(v) for v in values):
                        raise ValueError("Invalid TF transformation")

                    # Verify horizontal translation.
                    if abs(t.x) > 0.0001 or abs(t.y) > 0.0001:
                        raise ValueError(
                            "Horizontal translation requires point transformation"
                        )

                    # Verify identity rotation.
                    if (
                        abs(q.x) > 0.0001
                        or abs(q.y) > 0.0001
                        or abs(q.z) > 0.0001
                        or abs(abs(q.w) - 1.0) > 0.0001
                    ):
                        raise ValueError(
                            "Rotated scan requires point transformation"
                        )

                    # Vertical translation does not affect planar clearance.
                clearance = front_clearance(
                    scan.ranges, scan.angle_min, scan.angle_increment,
                    scan.range_min, scan.range_max, args.front_extent, args.half_width)
                odom = samples["odom"][0]
                if odom.child_frame_id not in ("base_link", "base_footprint"):
                    raise ValueError("Unexpected odometry child frame")
                position = odom.pose.pose.position
                xy = (position.x, position.y)
                if not all(math.isfinite(v) for v in xy):
                    raise ValueError("Invalid odometry position")
                if states.get("homed") is not True:
                    raise ValueError("Driver has not reported a homed robot")
                if states.get("runstopped") is not False:
                    raise ValueError("Runstop is active or unknown")
                if states.get("mode") != "navigation":
                    raise ValueError("Driver mode must be navigation")
                if args.execute:
                    if node.count_publishers(args.cmd_topic) != 1:
                        raise ValueError("Another velocity publisher exists; stop competing controllers")
                    if node.count_subscribers(args.cmd_topic) != 1:
                        raise ValueError("Expected exactly one velocity subscriber (Stretch driver)")
            except ValueError as error:
                reason = str(error)

            if reason is not None:
                publish_speed(0.0)
                if now - last_print >= 1.0:
                    print("STOP / WAIT:", reason)
                    last_print = now
                if driving or now - waiting_since >= 8.0:
                    print("Test ended. Correct the issue and start a new run.")
                    break
                continue

            if now - last_print >= 0.5:
                decision = "STOP" if clearance <= args.stop_distance + 0.10 else "FORWARD"
                print(f"Front clearance {clearance:.3f} m; decision {decision}; path {distance:.3f} m")
                last_print = now
            if not args.execute:
                if now - waiting_since >= 20.0:
                    exit_code = 0
                    break
                continue
            if clearance <= args.stop_distance + 0.10:
                publish_speed(0.0)
                print("Wall threshold reached. Stopped; no automatic restart.")
                exit_code = 0
                break
            if drive_started is None:
                drive_started = now
                previous_xy = xy
            step = math.dist(xy, previous_xy)
            previous_xy = xy
            if step > 0.20:
                print("STOP: implausible odometry jump")
                break
            distance += step
            if distance >= 0.75 or now - drive_started >= 20.0:
                print("STOP: travel/time limit reached before the wall threshold")
                break
            publish_speed(0.05)
            driving = True
    except KeyboardInterrupt:
        print("\nInterrupted. Sending zero velocity.")
        exit_code = 130
    finally:
        try:
            if pub is not None and rclpy.ok():
                for _ in range(3):
                    publish_speed(0.0)
                    time.sleep(0.05)
        finally:
            node.destroy_node()
            rclpy.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
