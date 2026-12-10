"""Persist repeatable, structure-connected LiDAR changes in an existing patrol map."""

import hashlib
import json
from io import BytesIO
import logging
import math
import os
from pathlib import Path
import tempfile
import threading
import time

from PIL import Image
import yaml

from .maps_api import load_layer
from .paths import occupancy_yaml

log = logging.getLogger(__name__)
MIN_VIEW_SEPARATION = 0.35
MIN_OBSERVATION_SPAN = 4.0
REQUIRED_PATROLS = 2
MAX_PENDING_CELLS = 4000
MAX_SCANS_PER_PATROL = 1500


def yaw(q):
    return math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))


def ray_cells(start, end):
    """Yield bottom-up occupancy grid coordinates along a segment."""
    x, y = start
    ex, ey = end
    dx, dy = abs(ex - x), -abs(ey - y)
    sx, sy = (1 if ex > x else -1), (1 if ey > y else -1)
    error = dx + dy
    while True:
        yield x, y
        if (x, y) == (ex, ey):
            return
        twice = error * 2
        if twice >= dy:
            error += dy
            x += sx
        if twice <= dx:
            error += dx
            y += sy


def atomic_write(destination, content, mode=None):
    file_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            file_name = output.name
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        if mode is not None:
            os.chmod(file_name, mode)
        os.replace(file_name, destination)
    finally:
        if file_name is not None:
            Path(file_name).unlink(missing_ok=True)


class PatrolEvidence:
    def __init__(self, root, name):
        self.yaml = occupancy_yaml(root, name).resolve()
        if self.yaml.parent.parent != root.resolve() or not self.yaml.is_file():
            raise ValueError("Patrol requires a map in the shared map library.")
        self.yaml_bytes = self.yaml.read_bytes()
        self.map = load_layer(root, name, "occupancy")
        self.path = Path(self.map["pgm_path"]).resolve()
        actual_image = (self.yaml.parent / yaml.safe_load(self.yaml_bytes)["image"]).resolve()
        if (self.path.parent != self.yaml.parent or self.path != actual_image
                or self.map["negate"] or self.map["mode"] != "trinary"):
            raise ValueError("LiDAR updates require a standard trinary occupancy map.")
        self.width, self.height = self.map["width"], self.map["height"]
        self.resolution = self.map["resolution"]
        if not 0.01 <= self.resolution <= 0.20:
            raise ValueError("LiDAR updates require a map resolution from 1 to 20 cm.")
        self.ox, self.oy, self.rotation = self.map["origin"]
        self.cos, self.sin = math.cos(self.rotation), math.sin(self.rotation)
        self.map.pop("pixels")
        self.occupied_threshold = self.map["occupied_thresh"]
        self.free_threshold = self.map["free_thresh"]
        self.image_bytes = self.path.read_bytes()
        with Image.open(BytesIO(self.image_bytes)) as image:
            if image.size != (self.width, self.height) or self.yaml.read_bytes() != self.yaml_bytes:
                raise ValueError("The occupancy map changed while patrol evidence was loading.")
            self.pixels = bytearray(image.convert("L").tobytes())
        self.sidecar = self.path.with_suffix(".patrol-evidence.json")
        self.source = self._digest(self.image_bytes)
        self.added, self.pending = self._restore()
        self.fixed = {i for i, value in enumerate(self.pixels)
                      if (255 - value) / 255 > self.occupied_threshold and i not in self.added}
        self.votes = {}
        self.last_stamp = -math.inf
        self.samples = 0

    def _digest(self, data):
        return hashlib.sha256(self.yaml_bytes + data).hexdigest()

    def _restore(self):
        try:
            saved = json.loads(self.sidecar.read_text(encoding="utf-8"))
            if saved["fingerprint"] != self.source:
                saved = saved.get("previous") or {}
            if saved.get("fingerprint") == self.source:
                added = {i: pixel for k, pixel in saved["added"].items()
                         if 0 <= (i := int(k)) < len(self.pixels) and 0 <= pixel <= 255}
                pending = {i: (state, count) for k, (state, count) in saved["pending"].items()
                           if 0 <= (i := int(k)) < len(self.pixels) and state in {"hit", "free"}
                           and 0 < count < REQUIRED_PATROLS}
                return added, pending
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        return {}, {}

    def _grid(self, x, y):
        dx, dy = x - self.ox, y - self.oy
        return (math.floor((dx * self.cos + dy * self.sin) / self.resolution),
                math.floor((-dx * self.sin + dy * self.cos) / self.resolution))

    def _index(self, x, y):
        if 0 <= x < self.width and 0 <= y < self.height:
            return (self.height - 1 - y) * self.width + x
        return None

    def _neighbors(self, index, radius=1):
        y, x = divmod(index, self.width)
        for row in range(max(0, y - radius), min(self.height, y + radius + 1)):
            for col in range(max(0, x - radius), min(self.width, x + radius + 1)):
                if row != y or col != x:
                    yield row * self.width + col

    def observe(self, msg, transform, grid):
        stamp = msg.header.stamp.sec + msg.header.stamp.nanosec / 1e9
        if stamp <= self.last_stamp or self.samples >= MAX_SCANS_PER_PATROL:
            return
        info = grid.info
        origin = info.origin
        if (grid.header.frame_id != "map" or (info.width, info.height) != (self.width, self.height)
                or abs(info.resolution - self.resolution) > 1e-5
                or math.dist((origin.position.x, origin.position.y), (self.ox, self.oy)) > 1e-4
                or abs(math.remainder(yaw(origin.orientation) - self.rotation, 2 * math.pi)) > 1e-4):
            return
        x, y = transform.translation.x, transform.translation.y
        bearing = yaw(transform.rotation)
        if not all(math.isfinite(value) for value in (x, y, bearing)):
            return
        start = self._grid(x, y)
        if self._index(*start) is None:
            return
        self.last_stamp = stamp
        self.samples += 1
        hits, clear = set(), set()
        for i in range(0, len(msg.ranges), max(1, len(msg.ranges) // 240)):
            distance = msg.ranges[i]
            if not max(msg.range_min, 0.40) <= distance <= min(msg.range_max, 6.0):
                continue  # No return (or a clipped ray) supplies no free evidence.
            angle = bearing + msg.angle_min + i * msg.angle_increment
            end = self._grid(x + distance * math.cos(angle), y + distance * math.sin(angle))
            index = self._index(*end)
            if index is not None:
                hits.add(index)
            cells = list(ray_cells(start, end))
            for gx, gy in cells[1:-max(2, math.ceil(0.20 / self.resolution))]:
                index = self._index(gx, gy)
                if index is not None:
                    clear.add(index)
        radius = max(2, math.ceil(0.13 / self.resolution))
        candidates = {index for index in hits if index not in self.fixed and index not in self.added
                      and (255 - self.pixels[index]) / 255 < self.free_threshold
                      and not any(neighbor in self.fixed for neighbor in self._neighbors(index))
                      and any(neighbor in self.fixed for neighbor in self._neighbors(index, radius))}
        # Adjacent coherent returns, clear rays and separated viewpoints distinguish
        # a structural change from a single isolated endpoint.
        confirmed_shape = {index for index in candidates
                           if any(neighbor in candidates for neighbor in self._neighbors(index))}
        for index in confirmed_shape | (clear & (self.added.keys() | self.pending.keys() | self.votes.keys())):
            if index in clear and index in hits:
                self._vote(index, "conflict", x, y, stamp)
            elif index in clear:
                self._vote(index, "free", x, y, stamp)
            else:
                self._vote(index, "hit", x, y, stamp)
        for index in hits & self.added.keys():
            self._vote(index, "hit", x, y, stamp)

    def _vote(self, cell, kind, x, y, stamp):
        vote = self.votes.get(cell)
        if vote is None:
            if len(self.votes) < MAX_PENDING_CELLS:
                self.votes[cell] = [kind, x, y, stamp, False, 1]
            return
        if vote[0] != kind:
            vote[0] = "conflict"
        elif vote[0] != "conflict":
            vote[5] += 1
            if stamp - vote[3] >= MIN_OBSERVATION_SPAN and math.hypot(x - vote[1], y - vote[2]) >= MIN_VIEW_SEPARATION:
                vote[4] = True

    def commit(self):
        if self.path.read_bytes() != self.image_bytes or self.yaml.read_bytes() != self.yaml_bytes:
            raise ValueError("The map was edited during patrol. Its edits were preserved.")
        previous_evidence = {"fingerprint": self.source, "added": dict(self.added), "pending": dict(self.pending)}
        marked = cleared = 0
        for cell, vote in self.votes.items():
            action, _, _, _, independent, readings = vote
            previous, visits = self.pending.pop(cell, (None, 0))
            eligible = action == ("free" if cell in self.added else "hit")
            if not eligible:
                continue
            if not independent or readings < 3:
                if previous == action:
                    self.pending[cell] = (previous, visits)
                continue
            count = visits + 1 if previous == action else 1
            if count < REQUIRED_PATROLS:
                self.pending[cell] = action, count
            elif action == "hit":
                self.added[cell] = self.pixels[cell]
                self.pixels[cell] = 0
                marked += 1
            else:
                self.pixels[cell] = self.added.pop(cell)
                cleared += 1
        # Keep a first revision for operator recovery, with unchanged YAML,
        # pixel geometry, and separate room, keepout and waypoint files.
        if marked or cleared:
            backup = self.path.with_suffix(".before-patrol.pgm")
            if not backup.exists():
                atomic_write(backup, self.image_bytes, self.path.stat().st_mode)
            data = f"P5\n{self.width} {self.height}\n255\n".encode("ascii") + self.pixels
        else:
            data = self.image_bytes
        evidence = {"fingerprint": self._digest(data), "added": self.added,
                    "pending": dict(list(self.pending.items())[-MAX_PENDING_CELLS:])}
        if marked or cleared:
            # Either image remains paired with its evidence if replacement is interrupted.
            evidence["previous"] = previous_evidence
        atomic_write(self.sidecar, json.dumps(evidence).encode("utf-8"))
        if marked or cleared:
            atomic_write(self.path, data, self.path.stat().st_mode)
        return {"state": "saved" if marked or cleared else "observed", "scans": self.samples,
                "marked": marked, "cleared": cleared, "pending": len(self.pending)}


class PatrolMap:
    """Lidar processing and IO run outside both the ROS executor and motion worker."""

    def __init__(self, root, sample, lock):
        self.root, self.sample, self.lock = root, sample, lock
        self.thread = None
        self.stop = threading.Event()
        self.commit_requested = False
        self.status = {"state": "idle"}

    def start(self, name):
        if self.thread is not None and self.thread.is_alive():
            return False
        self.stop.clear()
        self.commit_requested = False
        self.status = {"state": "observing", "map_name": name}
        self.thread = threading.Thread(target=self._run, args=(name,), daemon=True, name="patrol-lidar")
        self.thread.start()
        return True

    def finish(self, completed):
        self.commit_requested = completed
        self.stop.set()

    def _run(self, name):
        try:
            evidence = PatrolEvidence(self.root, name)
            while not self.stop.wait(0.75):
                sample = self.sample()
                if sample is not None:
                    evidence.observe(*sample)
            if self.commit_requested and evidence.samples:
                with self.lock:
                    if self.commit_requested:
                        result = evidence.commit()
                        self.status = {"map_name": name, **result}
            else:
                self.status = {"map_name": name, "state": "no evidence" if self.commit_requested else "discarded"}
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, yaml.YAMLError):
            log.exception("Could not update saved patrol map")
            self.status = {"map_name": name, "state": "error",
                           "detail": "Saved LiDAR evidence could not be applied. See the robot API log."}
