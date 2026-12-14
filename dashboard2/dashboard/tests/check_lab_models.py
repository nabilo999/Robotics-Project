"""Run against local fixture images and general-purpose weights. No ROS or robot writes."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import cv2
from benchmark_perception import compare
from stretch4_nav_webapp.face_access import FaceEncoder, match_face
from stretch4_nav_webapp.perception import CpuDetectors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("bus", type=Path)
    parser.add_argument("weights", type=Path)
    args = parser.parse_args()
    encoder = FaceEncoder()
    enrolled = []
    counts = [0, 0, 0]
    for row in json.loads((args.fixtures / "frames.json").read_text()):
        image = cv2.imread(str(args.fixtures / row["image"]))
        faces = encoder.observations(image)
        detected = [dict(label="face presence", box=b, confidence=None) for b, _ in faces]
        scores = compare(row["annotations"], detected, {"face presence"})
        counts = [a+b for a,b in zip(counts, scores)]
        vector = faces[0][1] if faces else None
        if row["image"] == "astronaut.png":
            assert vector
            enrolled = [dict(id="a", name="sample", embedding=vector)]
        elif row["image"] in ("hopper.jpg", "dark-hopper.jpg"):
            assert vector and enrolled and match_face(vector, enrolled) is None
        elif row["image"] == "dark-astronaut.png":
            assert vector is None, "Small face should remain unassigned"
            original = cv2.imread(str(args.fixtures / "astronaut.png"))
            dim = cv2.convertScaleAbs(original, alpha=.65)
            [(box, embedding)] = encoder.observations(dim)
            assert embedding and match_face(embedding, enrolled)
            print("Full-size dim portrait matched. Small portrait stayed unknown.")
        print(row["image"], scores, flush=True)
    print("Face matches/misses/false positives", counts)
    assert counts == [4, 0, 0]
    model = CpuDetectors(str(args.weights), 640)
    bus = cv2.imread(str(args.bus))
    for image in (bus, cv2.flip(bus, 1), cv2.convertScaleAbs(bus, alpha=.65)):
        start = perf_counter()
        labels = [d["label"] for d in model.detect(image, include_face=False)]
        print("Bus scene", labels, round(1000*(perf_counter()-start)), "ms")
        assert labels.count("bus") == 1 and labels.count("person") == 4


if __name__ == "__main__":
    main()
