"""Read-only evidence for a courtesy prompt during a stopped patrol."""

import math


def blocking_person(observations, path, position):
    if not position or len(path) < 2:
        return None
    index = min(range(len(path)), key=lambda i: math.dist(path[i], position))
    if math.dist(position, path[index]) > 0.4:
        return None
    corridor = []
    length = 0
    for start, end in zip(path[index:], path[index + 1:]):
        length += math.dist(start, end)
        if length > 1.6:
            break
        if length >= 0.25:
            corridor.append(end)
    for item in observations:
        point = item.get("map_xy")
        if (item.get("label") == "person" and point and item.get("stamp")
                and any(math.dist(point, waypoint) < 0.38 for waypoint in corridor)):
            return item["stamp"]
    return None
