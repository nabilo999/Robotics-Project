"""Presentation routes surveyed on Dashboard 3's edited big_map raster."""
import math

from .maps_api import load_layer, load_semantic_regions
from .perception import zone_at

# Pixel centers on the saved occupancy image, top-left origin.
FRONT = (747, 279)
CHAIR_BYPASS = (800, 261)
AISLE = (798, 200)
INSIDE = (850, 118)
DOOR = (840, 96)
OUTSIDE = (817, 94)
HALL = (705, 243)
INSPECT = (760, 317)
HALLWAY = [CHAIR_BYPASS, AISLE, INSIDE, DOOR, OUTSIDE, HALL, OUTSIDE, DOOR, INSIDE, AISLE, CHAIR_BYPASS, FRONT]


def world(pixel):
    x, y = pixel
    return -6.818 + (x + 0.5) * 0.05, -9.460 + (957.5 - y) * 0.05


def presentation_stops(root, routine):
    grid = load_layer(root, "big_map", "occupancy")
    if (grid["width"], grid["height"], grid["resolution"], grid["origin"]) != (
            956, 958, 0.05, [-6.818, -9.46, 0.0]):
        raise RuntimeError("The classroom map geometry has changed. Review the presentation route.")
    points = HALLWAY if routine == "hallway" else [INSPECT, FRONT]
    if any(grid["pixels"][y * grid["width"] + x] < 250 for x, y in [FRONT, *points]):
        raise RuntimeError("A presentation waypoint is no longer on clear floor.")
    if routine != "hallway":
        semantic = load_layer(root, "big_map", "semantic")
        zone = zone_at(semantic, load_semantic_regions(root, "big_map"), world(INSPECT))
        if zone["zone"] != "RESTRICTED" or not zone["enabled"]:
            raise RuntimeError("Restore the saved RESTRICTED inspection area or review the route.")
    stops = []
    for index, point in enumerate(points):
        x, y = world(point)
        look = (782, 339) if point == INSPECT else points[index + 1] if index + 1 < len(points) else AISLE
        dx, dy = world(look)
        stops.append({"x": x, "y": y, "yaw": math.atan2(dy - y, dx - x),
                      "name": "Front of class" if point == FRONT else "Inspect RESTRICTED" if point == INSPECT else "Hallway patrol"})
    return stops
