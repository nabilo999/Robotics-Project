"""Map-frame object landmarks, independent of the saved LiDAR occupancy grid."""

import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4

from .paths import occupancy_yaml

NEVER_PERSIST = {"person", "face presence", "cat", "dog", "bicycle", "car", "motorcycle",
                 "truck", "bus", "bird", "backpack", "handbag", "suitcase", "cell phone", "knife", "gun"}


class Landmarks:
    """A static-position Kalman update with class and innovation gates."""

    def __init__(self, root):
        self.root = root
        self.lock = RLock()
        self.map_name = None
        self.pending = []
        self.saved = []
        self.last_save = 0.0

    def _path(self, name):
        yaml = occupancy_yaml(self.root, name).resolve()
        if yaml.parent.parent != self.root.resolve() or not yaml.is_file():
            raise FileNotFoundError(name)
        return yaml.with_suffix(".objects.json")

    def _load(self, name):
        try:
            entries = json.loads(self._path(name).read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except FileNotFoundError:
            return []

    def read(self, name):
        with self.lock:
            return [dict(item) for item in self.saved] if self.map_name == name else self._load(name)

    def observe(self, name, observations, stamp):
        with self.lock:
            if name != self.map_name:
                self.saved = self._load(name)
                self.pending = []
                self.map_name = name
                self.last_save = 0.0
            self.pending = [t for t in self.pending if 0 <= stamp - t["last_seen"] < 90]
            used = set()
            dirty = False
            for observation in observations:
                label = observation["label"]
                xy = observation.get("map_xy")
                if not xy or not all(math.isfinite(x) for x in xy) or label.lower() in NEVER_PERSIST:
                    continue
                match = self._match(label, xy, used)
                if match is None:
                    match = dict(id=uuid4().hex, label=label, x=xy[0], y=xy[1], variance=0.09,
                                 sightings=0, first_seen=stamp, last_seen=stamp)
                    self.pending.append(match)
                used.add(match["id"])
                if match["sightings"] and stamp <= match["last_seen"]:
                    continue
                variance = max(0.01, match["variance"])
                gain = variance / (variance + 0.04)
                match["x"] += gain * (xy[0] - match["x"])
                match["y"] += gain * (xy[1] - match["y"])
                match["variance"] = (1 - gain) * variance
                match["sightings"] += 1
                match["last_seen"] = stamp
                if match in self.pending and match["sightings"] >= 4 and stamp - match["first_seen"] >= 5:
                    self.pending.remove(match)
                    self.saved.append(match)
                dirty |= match in self.saved
            if dirty and stamp > self.last_save + 1:
                self._save(name)
                self.last_save = stamp

    def _match(self, label, xy, used):
        best = None
        score = 5.99  # 95% chi-square gate for a two-dimensional measurement.
        for item in (*self.saved, *self.pending):
            if item["label"] != label or item["id"] in used:
                continue
            distance = (xy[0] - item["x"]) ** 2 + (xy[1] - item["y"]) ** 2
            residual = distance / (0.04 + max(0.01, item["variance"]))
            if residual < score and distance <= 0.45 ** 2:
                best, score = item, residual
        return best

    def _save(self, name):
        path = self._path(name)
        self.saved = sorted(self.saved, key=lambda item: item["last_seen"], reverse=True)[:500]
        temporary = None
        try:
            with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as file:
                temporary = Path(file.name)
                json.dump(self.saved, file)
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
