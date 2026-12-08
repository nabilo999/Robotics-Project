"""Bounded frontier candidates and a Nav2 keepout mask in the live SLAM frame."""

import math
from pathlib import Path


def validate_area(bounds, keepouts):
    for rect in [bounds, *keepouts]:
        if len(rect) != 4 or not all(math.isfinite(v) and abs(v) < 200 for v in rect):
            raise ValueError("Use finite map-frame rectangle coordinates in meters.")
        if not (rect[0] < rect[2] and rect[1] < rect[3]):
            raise ValueError("Each rectangle must use xmin, ymin, xmax, ymax in order.")
    if any(bounds[i + 2] - bounds[i] > 30 for i in (0, 1)):
        raise ValueError("Exploration is limited to 30 meters per side.")


def allowed(point, bounds, keepouts, margin=0.28):
    x, y = point
    xmin, ymin, xmax, ymax = bounds
    return (xmin + margin <= x <= xmax - margin and ymin + margin <= y <= ymax - margin
            and not any(a - margin <= x <= c + margin and b - margin <= y <= d + margin
                        for a, b, c, d in keepouts))


def grid_point(info, col, row):
    o = info.origin
    q = o.orientation
    yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y ** 2 + q.z ** 2))
    u, v = (col + 0.5) * info.resolution, (row + 0.5) * info.resolution
    return o.position.x + u * math.cos(yaw) - v * math.sin(yaw), o.position.y + u * math.sin(yaw) + v * math.cos(yaw)


def frontiers(grid, position, bounds, keepouts, attempts):
    """Find free approaches near unknown cells. Nav2 validates each path separately."""
    info = grid.info
    width, height = info.width, info.height
    step = max(1, round(0.38 / info.resolution))
    old = [(item["target"]["x"], item["target"]["y"]) for item in attempts]
    samples = {}
    for row in range(step, height - step):
        for col in range(step, width - step):
            i = row * width + col
            if grid.data[i] != 0:
                continue
            for dx, dy in ((step, 0), (-step, 0), (0, step), (0, -step)):
                if grid.data[(row + dy) * width + col + dx] != -1:
                    continue
                x, y = grid_point(info, col, row)
                distance = math.dist(position, (x, y))
                if distance < 0.6 or not allowed((x, y), bounds, keepouts):
                    continue
                if any(math.dist(p, (x, y)) < 0.50 for p in old):
                    continue
                key = (math.floor(x / 0.65), math.floor(y / 0.65))
                if key not in samples or distance < samples[key][0]:
                    nx, ny = grid_point(info, col + dx, row + dy)
                    samples[key] = (distance, {"x": x, "y": y, "yaw": math.atan2(ny - y, nx - x)})
    return [target for _, target in sorted(samples.values(), key=lambda sample: sample[0])]


def write_mask(directory, bounds, keepouts):
    from PIL import Image, ImageDraw
    import yaml

    directory = Path(directory)
    resolution = 0.05
    xmin, ymin, xmax, ymax = bounds
    origin = (xmin - 3, ymin - 3)
    width = math.ceil((xmax + 3 - origin[0]) / resolution)
    height = math.ceil((ymax + 3 - origin[1]) / resolution)
    image = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(image)

    def pixels(rect):
        left, bottom, right, top = rect
        return (round((left - origin[0]) / resolution),
                height - 1 - round((top - origin[1]) / resolution),
                round((right - origin[0]) / resolution),
                height - 1 - round((bottom - origin[1]) / resolution))

    draw.rectangle(pixels(bounds), fill=255)
    for rect in keepouts:
        draw.rectangle(pixels(rect), fill=0)
    image.save(directory / "exploration.pgm")
    path = directory / "exploration.yaml"
    path.write_text(yaml.safe_dump({
        "image": "exploration.pgm", "resolution": resolution, "origin": [*origin, 0.0],
        "negate": 0, "occupied_thresh": 0.65, "free_thresh": 0.25, "mode": "trinary",
    }), encoding="utf-8")
    return path
