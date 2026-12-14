"""Local enrollment, face matching, and advisory room policies."""

from io import BytesIO
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import threading
from uuid import uuid4

MODES = {"off", "allow_list", "deny_list"}
MAX_PHOTO = 4 * 1024 * 1024
MATCH_THRESHOLD = 0.55
MATCH_MARGIN = 0.08


def face_model_paths():
    return tuple(os.environ.get(key) for key in ("STRETCH_FACE_YUNET", "STRETCH_FACE_SFACE"))


def clean_policy(value):
    if value is None:
        return {"mode": "off", "identity_ids": []}
    mode, people = value["mode"], value["identity_ids"]
    if mode not in MODES or len(people) > 100 or any(
        len(key) != 32 or any(ch not in "0123456789abcdef" for ch in key) for key in people
    ):
        raise ValueError("Invalid room face access policy.")
    return {"mode": mode, "identity_ids": list(dict.fromkeys(people)) if mode != "off" else []}


def access_result(room, match):
    policy = (room or {}).get("face_access")
    if not policy or policy.get("mode") not in {"allow_list", "deny_list"}:
        return None
    if match is None:
        return "review"
    listed = match["id"] in policy.get("identity_ids", [])
    permitted = listed if policy["mode"] == "allow_list" else not listed
    return "allowed" if permitted else "barred"


def normalized(vector):
    if len(vector) != 128 or not all(math.isfinite(v) for v in vector):
        raise ValueError("Invalid SFace embedding.")
    magnitude = math.sqrt(sum(v * v for v in vector))
    if magnitude <= 1e-8:
        raise ValueError("Empty SFace embedding.")
    return [float(v) / magnitude for v in vector]


def match_face(vector, identities):
    scores = [(sum(a * b for a, b in zip(vector, entry["embedding"])), entry)
              for entry in identities]
    scores.sort(key=lambda candidate: candidate[0], reverse=True)
    if not scores:
        return None
    score, entry = scores[0]
    if score < MATCH_THRESHOLD or (len(scores) > 1 and score - scores[1][0] < MATCH_MARGIN):
        return None
    return {"id": entry["id"], "name": entry["name"], "similarity": round(score, 3)}


class FaceRegistry:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def snapshot(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(raw, list) or any(not isinstance(entry, dict) for entry in raw):
            raise ValueError("The face registry file has an invalid format.")
        return raw

    def list(self):
        return [{"id": entry["id"], "name": entry["name"]} for entry in self.snapshot()]

    def add(self, name, embedding):
        name = name.strip()
        if not name or len(name) > 64:
            raise ValueError("Enter a face label of 1 to 64 characters.")
        with self.lock:
            current = self.snapshot()
            if len(current) >= 100:
                raise ValueError("The face registry is full.")
            if any(person["name"].casefold() == name.casefold() for person in current):
                raise ValueError("That face label is already enrolled.")
            entry = {"id": uuid4().hex, "name": name, "embedding": normalized(embedding)}
            self._write([*current, entry])
            return {"id": entry["id"], "name": name}

    def remove(self, identity_id):
        with self.lock:
            current = self.snapshot()
            remaining = [entry for entry in current if entry["id"] != identity_id]
            if len(remaining) == len(current):
                return False
            self._write(remaining)
            return True

    def _write(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with NamedTemporaryFile(dir=self.path.parent, mode="w", encoding="utf-8", delete=False) as handle:
            temporary = Path(handle.name)
            try:
                json.dump(entries, handle, ensure_ascii=False, allow_nan=False)
                handle.flush()
                os.fsync(handle.fileno())
            except Exception:
                handle.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)


class FaceEncoder:
    """YuNet supplies the landmarks needed to align a face before SFace."""

    def __init__(self, recognize=True):
        import cv2

        yunet, sface = face_model_paths()
        if not yunet or not Path(yunet).is_file() or (recognize and (not sface or not Path(sface).is_file())):
            raise RuntimeError("Configure local YuNet and SFace ONNX models before enabling face ID.")
        if recognize and not hasattr(cv2, "FaceRecognizerSF"):
            raise RuntimeError("Install OpenCV 4 with SFace support.")
        self.cv = cv2
        self.detector = cv2.FaceDetectorYN.create(yunet, "", (320, 320), 0.90)
        self.encoder = cv2.FaceRecognizerSF.create(sface, "") if recognize else None

    def observations(self, image):
        height, width = image.shape[:2]
        scale = min(1.0, 800 / max(width, height))
        size = (max(1, int(width * scale)), max(1, int(height * scale)))
        small = image if scale == 1.0 else self.cv.resize(image, size)
        self.detector.setInputSize(size)
        _, faces = self.detector.detect(small)
        if faces is None:
            return []
        result = []
        for face in faces:
            x, y, w, h = face[:4]
            box = [max(0, int(x / scale)), max(0, int(y / scale)),
                   min(width, int((x + w) / scale)), min(height, int((y + h) / scale))]
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            embedding = None
            if self.encoder is not None and min(w, h) >= 48 and x >= 0 and y >= 0 and x + w <= size[0] and y + h <= size[1]:
                aligned = self.encoder.alignCrop(small, face)
                embedding = normalized(self.encoder.feature(aligned).reshape(-1).tolist())
            result.append((box, embedding))
        return result

    def enroll(self, data):
        import numpy as np
        from PIL import Image, ImageOps, UnidentifiedImageError

        if len(data) > MAX_PHOTO:
            raise ValueError("Use a JPEG or PNG photo no larger than 4 MiB.")
        try:
            with Image.open(BytesIO(data), formats=["JPEG", "PNG"]) as photo:
                if photo.width * photo.height > 12_000_000:
                    raise ValueError("Enrollment photos can have at most 12 million pixels.")
                bgr = np.asarray(ImageOps.exif_transpose(photo).convert("RGB"))[:, :, ::-1].copy()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Could not read the enrollment photo as JPEG or PNG.") from exc
        result = self.observations(bgr)
        if len(result) != 1 or result[0][1] is None:
            raise ValueError("Use a clear photo showing exactly one face.")
        return result[0][1]
