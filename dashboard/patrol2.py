"""Checkpoint patrol with zone-aware dashboard alerts. Distances are in map meters."""
from collections import deque
from itertools import cycle
from math import cos, floor, sin
from threading import Event, Lock
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, FiniteFloat


class Observation(BaseModel):
    run_id: str
    event_id: str = Field(min_length=1, max_length=128)
    kind: Literal["person", "weapon"]
    x: FiniteFloat
    y: FiniteFloat


class Patrol2:
    pause_seconds = 3

    def __init__(self):
        self.id = uuid4().hex
        self.pause = Event()
        self.lock = Lock()
        self.alerts = deque(maxlen=20)
        self.seen = deque(maxlen=256)
        self.zones = None
        self.resume_at = 0

    def zone_at(self, x, y):
        layer, names = self.zones
        ox, oy, yaw = layer["origin"]
        dx, dy = x - ox, y - oy
        col = floor((cos(yaw)*dx + sin(yaw)*dy) / layer["resolution"])
        row = layer["height"] - 1 - floor((-sin(yaw)*dx + cos(yaw)*dy) / layer["resolution"])
        if 0 <= col < layer["width"] and 0 <= row < layer["height"]:
            return names.get(layer["pixels"][row * layer["width"] + col], "unlabelled")
        return "unlabelled"

    def observe(self, event):
        with self.lock:
            if not self.zones or event.event_id in self.seen:
                return False
            zone = self.zone_at(event.x, event.y)
            if event.kind == "person" and zone != "unrestricted":
                return False
            self.seen.append(event.event_id)
            self.alerts.appendleft(dict(id=event.event_id, kind=event.kind, zone=zone))
            self.resume_at = monotonic() + self.pause_seconds
            self.pause.set()
            return True

    def snapshot(self):
        with self.lock:
            return dict(run_id=self.id, paused=self.pause.is_set(), alerts=list(self.alerts))

    def run(self, robot, map_name, route, stopped, destination):
        self.zones = robot.patrol_zones(map_name)
        robot.check_patrol_entry()
        for checkpoint in cycle(route):
            while not stopped.is_set():
                if self.pause.is_set():
                    # The canceled goal must finish before a replacement can be sent.
                    deadline = monotonic() + 6
                    while not robot.stationary():
                        if stopped.wait(0.1):
                            return
                        if monotonic() >= deadline:
                            raise RuntimeError("Could not confirm a stop for the alert.")
                    with self.lock:
                        remaining = self.resume_at - monotonic()
                        if remaining <= 0:
                            self.pause.clear()
                    if remaining > 0:
                        stopped.wait(min(remaining, 0.2))
                    continue
                destination(checkpoint["name"])
                if robot.patrol_leg(checkpoint, stopped, pause=self.pause):
                    break
            if stopped.is_set():
                return
