"""Camera-specific review alerts using the supplied two-stage detector."""

import hashlib
import json
import math
import os
from pathlib import Path

TARGETS = {"gun", "knife"}
MODELS = {
    "gun_knife_yolo11n.pt": "07241a8fc57d0f3fd29231dd72b9f452375745290b2185440de0165590997cb5",
    "mobileclip2_s0.safetensors": "ab91a1a0c4330d6b1913e24d5035dfdea15423316aaec649610c6b1c6ddd0e95",
}


def bundle_path():
    folder = os.environ.get("STRETCH_WEAPON_BUNDLE")
    return Path(folder).expanduser() if folder else None


def checksum_file(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def verified_weights(root, name):
    path = root / "models" / name
    if not path.is_file():
        raise RuntimeError(f"Missing {name} in the configured detector bundle.")
    if checksum_file(path) != MODELS[name]:
        raise RuntimeError(f"The checksum for {name} does not match the supplied detector.")
    return str(path)


def verified_label(labels, similarities, threshold, margin, targets=TARGETS):
    ranking = sorted(zip(labels, similarities), key=lambda result: result[1], reverse=True)
    label, score = ranking[0]
    if (label in targets and math.isfinite(score) and score >= threshold
            and score - ranking[1][1] >= margin):
        return label
    return None


def overlap(first, second):
    x0, y0, x1, y1 = first
    X0, Y0, X1, Y1 = second
    intersection = max(0, min(x1, X1) - max(x0, X0)) * max(0, min(y1, Y1) - max(y0, Y0))
    return intersection / max(1, (x1 - x0) * (y1 - y0) + (X1 - X0) * (Y1 - Y0) - intersection)


class ConfirmedWeapons:
    """Require two verified, overlapping views from the same camera."""

    def __init__(self, max_gap=3.0):
        self.previous = {}
        self.max_gap = max_gap

    def update(self, camera, stamp, candidates):
        previous_stamp, previous = self.previous.get(camera, (-math.inf, []))
        if stamp <= previous_stamp:
            return []
        self.previous[camera] = stamp, candidates
        if stamp - previous_stamp > self.max_gap:
            return []
        return [{**item, "kind": "prop" if item["label"] == "toy_gun" else "weapon"} for item in candidates if any(
            other["label"] == item["label"] and overlap(item["box"], other["box"]) >= 0.25
            for other in previous
        )]


class WeaponDetector:
    """The supplied YOLO11n model proposes boxes and MobileCLIP verifies crops."""

    def __init__(self, root, presentation_prop=False):
        self.presentation_prop = presentation_prop
        os.environ.setdefault("YOLO_AUTOINSTALL", "false")
        os.environ.setdefault("YOLO_OFFLINE", "true")
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        if root is None:
            raise RuntimeError("Set STRETCH_WEAPON_BUNDLE to the supplied detector folder.")
        detector_path = verified_weights(root, "gun_knife_yolo11n.pt")
        clip_path = verified_weights(root, "mobileclip2_s0.safetensors")
        config = json.loads((root / "config.json").read_text(encoding="utf-8"))
        prompts = json.loads((root / "prompts.json").read_text(encoding="utf-8"))
        if not TARGETS <= prompts.keys() or "toy_gun" not in prompts or not {"background", "other"} & prompts.keys():
            raise ValueError("The supplied weapon prompts must include targets and toy/background examples.")
        import open_clip
        import torch
        from timm.utils import reparameterize_model
        from ultralytics import YOLO, settings as ultralytics_settings
        from ultralytics.utils.events import events

        torch.set_num_threads(2)
        ultralytics_settings.update({"sync": False})
        events.enabled = False
        self.torch = torch
        self.detector = YOLO(detector_path, task="detect")
        if {str(value).strip().lower() for value in self.detector.names.values()} != TARGETS:
            raise ValueError("The detector must expose the supplied gun and knife classes.")
        self.threshold = float(config["verification_min_similarity"])
        self.margin = float(config["verification_min_margin"])
        self.alert_threshold = float(config["alert_confidence"])
        self.crop_padding = float(config["crop_padding"])
        model, _, self.preprocess = open_clip.create_model_and_transforms(
            "MobileCLIP2-S0", pretrained=clip_path, device="cpu", image_mean=(0, 0, 0),
            image_std=(1, 1, 1), image_interpolation="bilinear", image_resize_mode="shortest",
        )
        model.eval()
        model = reparameterize_model(model)
        tokenizer = open_clip.get_tokenizer("MobileCLIP2-S0")
        self.labels = list(prompts)
        categories = []
        with torch.inference_mode():
            for descriptions in prompts.values():
                tokens = tokenizer([f"a photo of {description}." for description in descriptions])
                feature = model.encode_text(tokens, normalize=True).mean(dim=0)
                categories.append(feature / feature.norm())
        self.text_features = torch.stack(categories)
        self.image_encoder = model.visual

    def detect(self, image):
        from PIL import Image, ImageOps

        result = self.detector.predict(image, imgsz=640, conf=self.alert_threshold, device="cpu",
                                       rect=False, verbose=False, iou=0.5, agnostic_nms=True, max_det=3)[0]
        verified = []
        height, width = image.shape[:2]
        for x0, y0, x1, y1, score, class_number in result.boxes.data.cpu().tolist():
            label = result.names[int(class_number)].strip().lower()
            xpad, ypad = (x1 - x0) * self.crop_padding, (y1 - y0) * self.crop_padding
            left, right = max(0, int(x0 - xpad)), min(width, int(x1 + xpad))
            top, bottom = max(0, int(y0 - ypad)), min(height, int(y1 + ypad))
            if right <= left or bottom <= top:
                continue
            crop = Image.fromarray(image[top:bottom, left:right, ::-1].copy())
            padded = ImageOps.pad(crop, (256, 256), method=Image.Resampling.BILINEAR, color=(127, 127, 127))
            tensor = self.preprocess(padded).unsqueeze(0)
            with self.torch.inference_mode():
                features = self.torch.nn.functional.normalize(self.image_encoder(tensor), dim=-1)
                similarities = (features @ self.text_features.T)[0].tolist()
            # Text verification must agree with the detector's proposed class.
            accepted = {"toy_gun"} if self.presentation_prop else TARGETS
            verified_class = verified_label(self.labels, similarities, self.threshold, self.margin, accepted)
            if verified_class == label or (verified_class == "toy_gun" and label == "gun"):
                verified.append({
                    "label": verified_class, "box": [int(x0), int(y0), int(x1), int(y1)],
                    "confidence": float(score),
                })
        return verified
