"""Hardware-independent checks used by the ROS wall-approach experiment."""
import math


def sample_is_fresh(received_at, stamp_seconds, now_monotonic, now_ros, max_age=0.5):
    """Check both reception time and acquisition time (same host/ROS clock)."""
    values = (received_at, stamp_seconds, now_monotonic, now_ros, max_age)
    return (
        all(math.isfinite(v) for v in values)
        and stamp_seconds > 0.0
        and 0.0 <= now_monotonic - received_at <= max_age
        and -0.05 <= now_ros - stamp_seconds <= max_age
    )


def front_clearance(ranges, angle_min, angle_increment, range_min, range_max,
                    front_extent, half_width, side_margin=0.05):
    """Return clearance ahead of a rectangular, stowed footprint in scan frame.

    Requires base_footprint, +X forward/+Y left. Unknown/invalid forward beams
    fail closed; all-infinite or no in-corridor returns also fail closed.
    This is a forward wall experiment, not full-footprint collision avoidance.
    """
    metadata = (angle_min, angle_increment, range_min, range_max,
                front_extent, half_width, side_margin)
    if (not all(math.isfinite(v) for v in metadata) or angle_increment <= 0
            or range_min < 0 or range_max <= range_min or front_extent <= 0
            or half_width <= 0 or side_margin < 0 or len(ranges) < 3):
        raise ValueError("Invalid scan metadata or footprint measurements")
    # Require coverage of the whole forward half-plane, including both sides.
    angle_max = angle_min + (len(ranges) - 1) * angle_increment
    if angle_min > -math.pi / 2 or angle_max < math.pi / 2:
        raise ValueError("Scan does not cover the complete forward half-plane")
    nearest_x = math.inf
    for i, r in enumerate(ranges):
        angle = angle_min + i * angle_increment
        if abs(angle) > math.pi / 2:
            continue
        if (math.isnan(r) or r == -math.inf or r < range_min
                or (r > range_max and r != math.inf)):
            raise ValueError("Invalid/unknown range in the forward half-plane")
        if r == math.inf:
            continue
        x, y = r * math.cos(angle), r * math.sin(angle)
        if x >= 0.0 and abs(y) <= half_width + side_margin:
            nearest_x = min(nearest_x, x)
    if not math.isfinite(nearest_x):
        raise ValueError("No finite LiDAR return in the forward travel corridor")
    return nearest_x - front_extent
