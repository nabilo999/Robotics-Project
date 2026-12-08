"""Operator-selected standoff around unclassified LiDAR returns."""

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

from .perception import rotate_translate


@dataclass(frozen=True)
class Clearance:
    enabled: bool = False
    person_m: float = 0.75
    robot_m: float = 0.60

    def __post_init__(self):
        if not isinstance(self.enabled, bool):
            raise ValueError("Clearance enabled must be true or false.")
        for value in (self.person_m, self.robot_m):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0.10 <= value <= 2.0:
                raise ValueError("Clearance must be between 0.10 and 2.00 meters.")

    @property
    def gap(self):
        return max(self.person_m, self.robot_m)

    def status(self):
        return {**asdict(self), "effective_gap_m": self.gap if self.enabled else None}


def load_clearance(path: Path):
    try:
        return Clearance(**json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return Clearance()


def save_clearance(path: Path, profile: Clearance):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as staged:
        temporary = Path(staged.name)
        try:
            json.dump(asdict(profile), staged, indent=2)
            staged.write("\n")
        except Exception:
            staged.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def nearest_return(scan, transform):
    """Return the nearest visible surface measured from the base origin."""
    nearest = math.inf
    has_reading = False
    for i, distance in enumerate(scan.ranges):
        if distance == math.inf:
            has_reading = True
            continue
        if not math.isfinite(distance) or not (scan.range_min <= distance <= scan.range_max):
            continue
        angle = scan.angle_min + i * scan.angle_increment
        x, y = rotate_translate((distance * math.cos(angle), distance * math.sin(angle), 0.0), transform)
        nearest = min(nearest, math.hypot(x, y))
        has_reading = True
    return nearest if has_reading else None


def guard_reason(profile, surface, radius, linear_speed):
    if not math.isfinite(radius) or surface is None or math.isnan(surface):
        return "Waiting for a current Nav2 footprint and filtered LiDAR clearance."
    gap = surface - radius
    # Allow for the dashboard's sampling interval and in-flight braking.
    threshold = profile.gap + 0.10 + 0.5 * linear_speed
    if gap < threshold:
        return f"Clearance stop. LiDAR saw an obstacle {max(0, gap):.2f} m from the footprint. Requested gap {profile.gap:.2f} m."
    return None


def inflation_for(original, radius, gap):
    """Only increase the cost of passing near obstacles relative to stock Nav2."""
    original_radius, original_scale = original
    return max(original_radius, radius + gap + 0.10), min(original_scale, -math.log(0.4) / gap)
