import json
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

TARGET_LABELS = {"gun", "knife", "toy_gun"}
DISPLAY_NAMES = {"gun": "Gun-like object", "knife": "Knife", "toy_gun": "Toy blaster"}

@dataclass(frozen=True)
class Frame:
    sequence: int
    captured_at: float
    image: object


@dataclass(frozen=True)
class DetectionResult:
    frame: Frame
    detections: list
    inference_ms: float
    detection_fps: float


def load_settings(path, overrides=None):
    config_path = Path(path).resolve()
    settings = json.loads(config_path.read_text(encoding="utf-8"))
    for name, value in (overrides or {}).items():
        if value is not None:
            settings[name] = value
    integer_names = (
        "image_size", "cpu_threads", "capture_width", "capture_height",
        "capture_fps", "confirmation_frames", "max_tracks", "max_detections"
    )
    for name in integer_names:
        if type(settings[name]) is not int or settings[name] < 1:
            raise ValueError(f"{name} must be a positive integer")
    if type(settings["camera_index"]) is not int or settings["camera_index"] < 0:
        raise ValueError("camera_index must be a nonnegative integer")
    if settings["image_size"] % 32:
        raise ValueError("image_size must be a multiple of 32")
    nonnegative_names = {"confirmation_seconds", "verification_min_margin", "crop_padding"}
    numeric_names = (
        "camera_timeout", "overlay_seconds", "max_result_age", "confirmation_seconds",
        "confidence", "alert_confidence", "verification_hz", "verification_interval",
        "verification_ttl", "verification_min_similarity", "verification_min_margin",
        "crop_padding", "track_iou", "track_expiry_seconds"
    )
    for name in numeric_names:
        value = settings[name]
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{name} must be a finite number")
        if value < 0 or (value == 0 and name not in nonnegative_names):
            raise ValueError(f"Invalid {name}: {value}")
    if not 0 < settings["confidence"] <= settings["alert_confidence"] <= 1:
        raise ValueError("Require 0 < confidence <= alert_confidence <= 1")
    if settings["verification_ttl"] < settings["verification_interval"]:
        raise ValueError("verification_ttl must be at least verification_interval")
    if settings["max_tracks"] < settings["max_detections"]:
        raise ValueError("max_tracks must be at least max_detections")
    if any(settings[name] > 1 for name in ("track_iou", "verification_min_similarity", "crop_padding")):
        raise ValueError("track_iou, verification_min_similarity, and crop_padding must be at most one")
    if settings["verification_min_margin"] > 2:
        raise ValueError("verification_min_margin must be at most two")
    if settings["backend"] not in {"auto", "torch", "openvino"}:
        raise ValueError("backend must be auto, torch, or openvino")
    if settings["recognition"] not in {"text", "reference", "both"}:
        raise ValueError("recognition must be text, reference, or both")
    if settings["mode"] not in {"verified", "yolo"}:
        raise ValueError("mode must be verified or yolo")
    if settings["view"] not in {"live", "analyzed"}:
        raise ValueError("view must be live or analyzed")
    for name in ("reference_min_similarity", "reference_min_margin"):
        value = settings[name]
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a finite number from zero to one")
    if any(not isinstance(settings[name], str) or not settings[name] for name in ("device", "verification_device")):
        raise ValueError("device and verification_device must be nonempty strings")
    if type(settings["show_candidates"]) is not bool:
        raise ValueError("show_candidates must be true or false")
    if not isinstance(settings["alert_labels"], list) or not settings["alert_labels"]:
        raise ValueError("alert_labels must be a nonempty list")
    if any(label not in TARGET_LABELS for label in settings["alert_labels"]):
        raise ValueError("alert_labels may contain gun, knife, and toy_gun")
    settings["root"] = config_path.parent
    return settings


def save_json(path, data):
    path = Path(path)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    temporary_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(path)


def output_folder(settings):
    return settings["root"] / "captures"


def create_event(settings, detection, frame=None, test=False):
    return {
        "id": uuid.uuid4().hex,
        "detected_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "label": detection["label"],
        "model_score": detection["score"],
        "box_xyxy": detection.get("box"),
        "track_id": detection.get("track_id"),
        "verification": detection.get("verification"),
        "source": "test" if test else settings["mode"],
        "detector": "cosgun99/gun-knife-yolo11n",
        "verifier": "timm/MobileCLIP2-S0-OpenCLIP" if settings["mode"] == "verified" and not test else None,
        "camera_id": f"camera-{settings['camera_index']}",
        "frame_sequence": frame.sequence if frame else None,
        "frame_age_ms": (time.monotonic() - frame.captured_at) * 1000 if frame else None,
        "site": settings["site"],
        "building_zone": settings["building_zone"],
        "robot_position_xyz": None,
        "status": "new",
        "test_alert": test
    }


