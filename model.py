import hashlib
import os
import shutil
import time
import urllib.request
from pathlib import Path

from core import DISPLAY_NAMES

YOLO_REVISION = "572728ceaad5f1b5e3344da0a98e043749c49427"
YOLO_CHECKSUM = "07241a8fc57d0f3fd29231dd72b9f452375745290b2185440de0165590997cb5"
YOLO_URL = f"https://huggingface.co/cosgun99/gun-knife-yolo11n/resolve/{YOLO_REVISION}/best.pt"
CLIP_REVISION = "095906d28bf54d7584dc411e8ffe448f34289e05"
CLIP_CHECKSUM = "ab91a1a0c4330d6b1913e24d5035dfdea15423316aaec649610c6b1c6ddd0e95"
CLIP_URL = f"https://huggingface.co/timm/MobileCLIP2-S0-OpenCLIP/resolve/{CLIP_REVISION}/open_clip_model.safetensors"

def download_weight(folder, filename, url, expected_checksum, notify=print):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / filename
    if path.exists():
        with path.open("rb") as model_file:
            actual_checksum = hashlib.file_digest(model_file, "sha256").hexdigest()
        if actual_checksum != expected_checksum:
            raise ValueError(f"Model checksum mismatch: {path}. Remove it and retry.")
        return path
    notify(f"Downloading {filename}...")
    temporary_path = path.with_suffix(".download")
    checksum = hashlib.sha256()
    received = 0
    last_update = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, temporary_path.open("wb") as model_file:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                model_file.write(chunk)
                checksum.update(chunk)
                received += len(chunk)
                if time.monotonic() - last_update >= 1:
                    notify(f"Downloading {filename}: {received / 1_000_000:.0f} MB")
                    last_update = time.monotonic()
        if checksum.hexdigest() != expected_checksum:
            raise ValueError("Model checksum mismatch; download was not accepted")
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


def yolo_weight_path(settings, notify=print):
    return download_weight(settings["root"] / "models", "gun_knife_yolo11n.pt", YOLO_URL, YOLO_CHECKSUM, notify)


def clip_weight_path(settings, notify=print):
    return download_weight(settings["root"] / "models", "mobileclip2_s0.safetensors", CLIP_URL, CLIP_CHECKSUM, notify)


class YoloDetector:
    def __init__(self, settings, notify=print):
        os.environ["YOLO_AUTOINSTALL"] = "false"
        os.environ["YOLO_OFFLINE"] = "true"
        ultralytics_folder = settings["root"] / ".ultralytics" / "Ultralytics"
        ultralytics_folder.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("YOLO_CONFIG_DIR", str(ultralytics_folder.parent))
        import importlib.util
        import torch
        from ultralytics import YOLO, settings as ultralytics_settings
        from ultralytics.utils.events import events

        ultralytics_settings.update({"sync": False})
        events.enabled = False
        torch.set_num_threads(settings["cpu_threads"])
        self.settings = settings
        weight_path = yolo_weight_path(settings, notify)
        backend = settings["backend"]
        device = settings["device"]
        if backend == "auto":
            if device.startswith("intel:"):
                backend = "openvino"
            elif device == "auto" and torch.cuda.is_available():
                backend = "torch"
            elif importlib.util.find_spec("openvino"):
                backend = "openvino"
            else:
                backend = "torch"
        if backend == "openvino":
            if importlib.util.find_spec("openvino") is None:
                raise RuntimeError("Install openvino to use the OpenVINO backend")
            if device not in {"auto", "cpu", "intel:cpu", "intel:gpu", "intel:npu"}:
                raise ValueError("Invalid OpenVINO device")
            device = "intel:cpu" if device in {"auto", "cpu"} else device
            export_folder = weight_path.parent / f"gun_knife_{YOLO_CHECKSUM[:8]}_{settings['image_size']}_openvino_model"
            if not (export_folder / "metadata.yaml").exists():
                notify("Exporting the OpenVINO model for this image size...")
                created_folder = Path(YOLO(str(weight_path)).export(
                    format="openvino", imgsz=settings["image_size"], dynamic=False,
                    half=False, device="cpu"
                ))
                if export_folder.exists():
                    shutil.rmtree(export_folder)
                created_folder.rename(export_folder)
            self.model = YOLO(str(export_folder), task="detect")
        else:
            if device == "auto":
                device = "0" if torch.cuda.is_available() else "cpu"
            if device.startswith("intel:"):
                raise ValueError("Use the OpenVINO backend for an Intel device")
            self.model = YOLO(str(weight_path), task="detect")
        self.backend = backend
        self.device = device
        notify(f"Loading {backend} on {device}; warming up...")
        import numpy as np

        self.predict(np.zeros((settings["capture_height"], settings["capture_width"], 3), dtype=np.uint8))
        model_names = {str(name).strip().lower() for name in self.model.names.values()}
        if model_names != {"gun", "knife"}:
            raise ValueError(f"Unexpected YOLO classes: {self.model.names}")
        notify(f"YOLO ready: {backend} on {device}")

    def predict(self, image):
        result = self.model.predict(
            image,
            imgsz=self.settings["image_size"],
            conf=self.settings["confidence"],
            device=self.device,
            rect=False,
            verbose=False,
            save=False,
            iou=0.5,
            agnostic_nms=True,
            max_det=self.settings["max_detections"]
        )[0]
        detections = []
        for x1, y1, x2, y2, score, class_number in result.boxes.data.cpu().tolist():
            detections.append({
                "label": result.names[int(class_number)].strip().lower(),
                "score": float(score),
                "box": [float(x1), float(y1), float(x2), float(y2)]
            })
        return detections


def annotate(image, detections, settings):
    import cv2

    annotated = image.copy()
    for detection in detections:
        state = detection.get("state", "pending")
        if state == "rejected" or (state != "accepted" and not settings["show_candidates"]):
            continue
        x1, y1, x2, y2 = map(int, detection["box"])
        color = (150, 150, 150)
        label = "Checking" if state == "pending" else "Uncertain"
        if state == "accepted":
            label = DISPLAY_NAMES.get(detection["label"], detection["label"])
            color = (255, 200, 30) if detection["label"] == "toy_gun" else (0, 140, 255)
        box_text = f"{label} | Y {detection['score']:.2f}"
        verification = detection.get("verification", {})
        if verification.get("reference_similarity") is not None:
            box_text += f" R {verification['reference_similarity']:.2f} [{verification['reference_name']}]"
        if verification.get("similarity") is not None:
            box_text += f" C {verification['similarity']:.2f}"
        elif state == "accepted" and settings["mode"] == "yolo":
            box_text += " (unverified)"
        cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
        cv2.putText(
            annotated, box_text, (x1, max(18, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2
        )
    return annotated


