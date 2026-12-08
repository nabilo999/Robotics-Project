"""Compare passive detectors on identical labeled images and report CPU use."""

import argparse
import json
from pathlib import Path
import statistics
import time

from stretch4_nav_webapp.perception import CpuDetectors, cascade_file


def iou(a, b):
    overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area_a = max(0, a[2] - a[0]) * max(0, a[3] - a[1])
    area_b = max(0, b[2] - b[0]) * max(0, b[3] - b[1])
    return overlap / max(1, area_a + area_b - overlap)


def compare(annotations, detections, labels):
    unmatched = [item for item in annotations if item["label"] in labels]
    false = matched = 0
    for prediction in sorted(detections, key=lambda item: -(item["confidence"] or 0)):
        if prediction["label"] not in labels:
            continue
        matches = [(iou(prediction["box"], truth["box"]), index)
                   for index, truth in enumerate(unmatched) if truth["label"] == prediction["label"]]
        overlap, index = max(matches, default=(0, 0))
        if overlap >= 0.40:
            unmatched.pop(index)
            matched += 1
        else:
            false += 1
    return matched, len(unmatched), false


def benchmark(detector, frames, labels, repeat, confidence):
    detector.detect(frames[0][0], confidence)
    times = []
    cpu_start, wall_start = time.process_time(), time.perf_counter()
    matched = missed = false = 0
    for round_number in range(repeat):
        for image, annotations in frames:
            start = time.perf_counter()
            detections = detector.detect(image, confidence)
            times.append((time.perf_counter() - start) * 1000)
            if round_number == 0:
                scores = compare(annotations, detections, labels)
                matched += scores[0]
                missed += scores[1]
                false += scores[2]
    elapsed = time.perf_counter() - wall_start
    return {"matches": matched, "misses": missed, "false_detections": false,
            "median_ms": round(statistics.median(times), 2),
            "p95_ms": round(sorted(times)[max(0, int(len(times) * 0.95) - 1)], 2),
            "frames_per_second": round(len(times) / elapsed, 2),
            "mean_cpu_cores": round((time.process_time() - cpu_start) / elapsed, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="JSON array with image and annotations fields. Boxes use x0, y0, x1, y1.")
    parser.add_argument("--setting", required=True, choices=["offline", "simulated-mapping", "stretch-mapping", "stretch-idle"])
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--confidence", type=float, default=0.35)
    parser.add_argument("--cascade", action="append", default=[], help="OpenCV installed cascade filename")
    parser.add_argument("--weights", action="append", default=[], help="Local CPU-compatible .onnx or .pt model")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("Repeat must be at least 1.")
    base = CpuDetectors()
    records = json.loads(args.manifest.read_text(encoding="utf-8"))
    frames = [(base.cv.imread(str(args.manifest.parent / item["image"])), item["annotations"]) for item in records]
    if not frames or any(image is None for image, _ in frames):
        parser.error("Every labeled image must exist and decode.")
    results = {}
    for name in args.cascade or ["haarcascade_frontalface_default.xml", "haarcascade_frontalface_alt2.xml"]:
        detector = CpuDetectors()
        detector.face = detector.cv.CascadeClassifier(cascade_file(detector.cv, name))
        if detector.face.empty():
            parser.error(f"Cascade unavailable: {name}")
        results[name] = benchmark(detector, frames, {"face presence"}, args.repeat, args.confidence)
    object_labels = {ann["label"] for _, items in frames for ann in items} - {"face presence"}
    if args.weights and not object_labels:
        parser.error("Supply person or furniture annotations when comparing object models.")
    for weights in args.weights:
        results[weights] = benchmark(CpuDetectors(weights), frames, object_labels, args.repeat, args.confidence)
    print(json.dumps({"setting": args.setting, "frames": len(frames), "confidence": args.confidence,
                      "models": results}, indent=2))


if __name__ == "__main__":
    main()
