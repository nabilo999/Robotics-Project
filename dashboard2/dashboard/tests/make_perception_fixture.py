"""Annotate the two public sample portraits and generate three regression variants."""

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Folder containing astronaut.png and hopper.jpg")
    root = parser.parse_args().directory
    frames = []
    for name, box in (("astronaut.png", [176, 71, 270, 178]), ("hopper.jpg", [154, 134, 374, 338])):
        image = cv2.imread(str(root / name))
        if image is None:
            parser.error(f"Could not read {root / name}")
        frames.append({"image": name, "annotations": [{"label": "face presence", "box": box}]})
        dark = cv2.GaussianBlur(cv2.resize(image, None, fx=0.5, fy=0.5), (7, 7), 1.0)
        cv2.imwrite(str(root / ("dark-" + name)), (dark * 0.35).astype(np.uint8))
        frames.append({"image": "dark-" + name,
                       "annotations": [{"label": "face presence", "box": [round(v / 2) for v in box]}]})
        if name == "astronaut.png":
            cv2.imwrite(str(root / "equipment.png"), image[240:, :, :])
    frames.append({"image": "equipment.png", "annotations": []})
    (root / "frames.json").write_text(json.dumps(frames, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
