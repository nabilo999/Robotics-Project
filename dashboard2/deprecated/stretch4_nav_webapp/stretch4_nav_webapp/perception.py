"""Optional, passive presence and object observations from Stretch camera topics."""

import logging
import math
import os
from collections import deque
from itertools import cycle
from pathlib import Path
import threading
import time

from .maps_api import load_layer, load_semantic_regions
from .face_access import FaceEncoder, access_result, face_model_paths, match_face
from .weapon_detection import ConfirmedWeapons, WeaponDetector, bundle_path

log = logging.getLogger(__name__)
UNKNOWN = "Zone unknown"
SOURCES = {
    "right_head": {"color": "/cameras_head/right/image_raw/compressed"},
    "left_head": {"color": "/cameras_head/left/image_raw/compressed"},
    "center_head": {"color": "/cameras_head/center/image_raw/compressed"},
    "left_gripper": {"color": "/cameras_gripper/left/image_raw/compressed"},
    "right_gripper": {"color": "/cameras_gripper/right/image_raw/compressed"},
    "head_stereo": {
        "color": "/cameras_head/stereo/left/image_rect",
        "right": "/cameras_head/stereo/right/image_rect",
        "left_info": "/cameras_head/stereo/left/camera_info",
        "right_info": "/cameras_head/stereo/right/camera_info",
    },
}
def cascade_file(cv, filename):
    bundled = getattr(getattr(cv, "data", None), "haarcascades", "/usr/share/opencv4/haarcascades")
    return str(Path(os.environ.get("STRETCH_CASCADE_DIR", bundled)) / filename)


def zone_at(grid, rooms, xy):
    """Accept a zone only when the projected point is clear of all raster boundaries."""
    if grid is None or xy is None or not all(math.isfinite(v) for v in xy):
        return {"zone": UNKNOWN, "room_id": None, "enabled": None}
    ox, oy, yaw = grid["origin"]
    dx, dy = xy[0] - ox, xy[1] - oy
    r = grid["resolution"]
    x = math.floor((dx * math.cos(yaw) + dy * math.sin(yaw)) / r)
    y = grid["height"] - 1 - math.floor((-dx * math.sin(yaw) + dy * math.cos(yaw)) / r)
    distance = max(1, math.ceil(0.18 / r))
    width, height = grid["width"], grid["height"]
    if (x - distance < 0 or x + distance >= width or y - distance < 0 or y + distance >= height):
        return {"zone": UNKNOWN, "room_id": None, "enabled": None}
    pixels = grid["pixels"]
    room_id = pixels[y * width + x]
    if room_id:
        distinct = {pixels[i * width + j]
                    for i in range(y - distance, y + distance + 1)
                    for j in range(x - distance, x + distance + 1)}
        if distinct == {room_id}:
            room = next((item for item in rooms if item["id"] == room_id), None)
            if room:
                return {"zone": room["name"], "room_id": room_id,
                        "enabled": room.get("detection_enabled") is True}
    return {"zone": UNKNOWN, "room_id": None, "enabled": None}


def stamp(header):
    return header.stamp.sec + header.stamp.nanosec / 1e9


def rotate_translate(point, transform):
    """Apply the frame's full quaternion and translation, including head tilt."""
    x, y, z = point
    q, t = transform.rotation, transform.translation
    a = 2 * (q.y * z - q.z * y)
    b = 2 * (q.z * x - q.x * z)
    c = 2 * (q.x * y - q.y * x)
    return (t.x + x + q.w * a + q.y * c - q.z * b,
            t.y + y + q.w * b + q.z * a - q.x * c)


class CpuDetectors:
    def __init__(self, model_path=None):
        import cv2
        import numpy

        self.cv = cv2
        self.np = numpy
        if not hasattr(cv2, "CascadeClassifier"):
            raise RuntimeError("Install OpenCV 4.x with CascadeClassifier for face presence.")
        self.cv.setNumThreads(2)
        self.face = self.cv.CascadeClassifier(cascade_file(cv2, "haarcascade_frontalface_default.xml"))
        if self.face.empty():
            raise RuntimeError("OpenCV frontal face cascade could not be loaded.")
        self.objects = None
        if model_path:
            if not Path(model_path).is_file() or Path(model_path).suffix not in {".onnx", ".pt"}:
                raise RuntimeError("Configure a local .onnx or .pt object model file.")
            os.environ.setdefault("YOLO_AUTOINSTALL", "false")
            from ultralytics import YOLO

            self.objects = YOLO(model_path)

    def detect(self, image, confidence=0.35, include_face=True):
        observations = self._face_observations(image) if include_face else []
        if self.objects is not None:
            prediction = self.objects.predict(image, conf=confidence, device="cpu", verbose=False)[0]
            if prediction.boxes is None:
                raise RuntimeError("Use a general-object model that returns detection boxes.")
            for box, class_id, score in zip(prediction.boxes.xyxy.tolist(), prediction.boxes.cls.tolist(),
                                             prediction.boxes.conf.tolist()):
                label = prediction.names[int(class_id)]
                observations.append({"label": label, "box": [int(v) for v in box], "confidence": score})
        return observations

    def _face_observations(self, image):
        gray = self.cv.cvtColor(image, self.cv.COLOR_BGR2GRAY)
        # Keep the frontal-face pass bounded on the CPU.
        scale = min(1.0, 800 / gray.shape[1])
        small = self.cv.resize(gray, None, fx=scale, fy=scale) if scale < 1 else gray
        faces = self.face.detectMultiScale(small, scaleFactor=1.15, minNeighbors=5, minSize=(20, 20))
        return [
            {"label": "face presence", "box": [int(v / scale) for v in (x, y, x + w, y + h)],
             "confidence": None} for x, y, w, h in faces
        ]


class Perception:
    def __init__(self, maps_root, robot_context, registry=None):
        self.maps_root = maps_root
        self.robot_context = robot_context
        self.lock = threading.RLock()
        self.enabled = threading.Event()
        self.thread = None
        self.registry = registry
        self.latest = {}
        self.state = "off"
        self.sources = ()
        self.face_id = False
        self.weapon_alerts = False

    def start(self, sources, face_id=False, weapon_alerts=False):
        with self.lock:
            selection = tuple(dict.fromkeys([sources] if isinstance(sources, str) else sources))
            if not selection or any(source not in SOURCES for source in selection):
                raise ValueError("Select at least one supported camera.")
            if self.thread and self.thread.is_alive():
                if self.enabled.is_set() and (self.sources, self.face_id, self.weapon_alerts) == (selection, face_id, weapon_alerts):
                    return self.status()
                raise RuntimeError("Stop detection before changing cameras or detection options.")
            if face_id and (self.registry is None or not all(face_model_paths())):
                raise RuntimeError("Configure the local face models before enabling Face ID.")
            if weapon_alerts and bundle_path() is None:
                raise RuntimeError("Configure the supplied weapon bundle before enabling weapon alerts.")
            self.sources = selection
            self.face_id = face_id
            self.weapon_alerts = weapon_alerts
            self.state = "starting"
            self.latest.clear()
            self.error = None
            self.model = os.environ.get("STRETCH_DETECTOR_WEIGHTS")
            self.topics = {}
            self.enabled.set()
            self.thread = threading.Thread(target=self._run, daemon=True, name="stretch-perception")
            self.thread.start()
            return self.status()

    def stop(self):
        with self.lock:
            self.enabled.clear()
            self.latest.clear()
            self.state = "off"
            return self.status()

    def status(self, private=True):
        with self.lock:
            context = self.robot_context()
            now = time.monotonic()
            observations = [dict(item) for age, observed_context, results in self.latest.values()
                            if context == observed_context and now - age < 2.5 for item in results]
            if not private:
                for item in observations:
                    item.pop("face_match", None)
            else:
                try:
                    enrolled = {person["id"] for person in self.registry.list()} if self.face_id and self.registry else set()
                except (OSError, ValueError, KeyError):
                    enrolled = set()
                for item in observations:
                    if item.get("face_match") and item["face_match"]["id"] not in enrolled:
                        item.pop("face_match")
                        if item.get("room_access"):
                            item["room_access"] = "review"
            return {"state": self.state, "source": self.sources[0] if self.sources else None, "sources": list(self.sources),
                    "error": getattr(self, "error", None), "publishers": getattr(self, "topics", {}),
                    "object_model": bool(getattr(self, "model", None)),
                    "object_model_configured": bool(os.environ.get("STRETCH_DETECTOR_WEIGHTS")),
                    "face_id": self.face_id, "weapon_alerts": self.weapon_alerts,
                    "face_models_configured": all(face_model_paths()), "weapon_bundle_configured": bundle_path() is not None,
                    "observations": observations}

    def _run(self):
        node = None
        executor = None
        try:
            import rclpy
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import qos_profile_sensor_data
            from sensor_msgs.msg import CameraInfo, CompressedImage, Image
            from tf2_ros import Buffer, TransformListener

            detector = CpuDetectors(self.model)
            face_encoder = FaceEncoder() if self.face_id else None
            weapon_detector = WeaponDetector(bundle_path()) if self.weapon_alerts else None
            # Leave time for the worker to visit every selected camera before a second vote.
            weapon_votes = ConfirmedWeapons(max_gap=max(3.0, 0.75 * len(self.sources)))
            if not rclpy.ok():
                rclpy.init(args=None)
            node = rclpy.create_node("stretch_dashboard_perception")
            tf = Buffer()
            listener = TransformListener(tf, node, spin_thread=False)
            feeds = {key: topic for source in self.sources for key, topic in SOURCES[source].items()
                     if key != "color"}
            feeds.update({source: SOURCES[source]["color"] for source in self.sources})
            buffers = {topic: deque(maxlen=8) for topic in feeds.values()}
            for key, topic in feeds.items():
                msg_type = CameraInfo if key.endswith("_info") else (CompressedImage if topic.endswith("/compressed") else Image)
                node.create_subscription(msg_type, topic, lambda msg, topic_name=topic: buffers[topic_name].append(msg),
                                         qos_profile_sensor_data)
            executor = SingleThreadedExecutor()
            executor.add_node(node)
            self.state = "waiting for frames"
            next_pass = 0
            seen = {}
            cameras = cycle(self.sources)
            while self.enabled.is_set():
                executor.spin_once(timeout_sec=0.03)
                now = time.monotonic()
                if now < next_pass:
                    continue
                source = next(cameras)
                self.topics = {topic: node.count_publishers(topic) for topic in buffers}
                context = self.robot_context()
                if context is None:
                    self.stop()
                    break
                topics = SOURCES[source]
                color_buffer = buffers[topics["color"]]
                color = color_buffer[-2] if len(color_buffer) >= 2 and source == "head_stereo" else (color_buffer[-1] if color_buffer else None)
                age = node.get_clock().now().nanoseconds / 1e9 - stamp(color.header) if color else math.inf
                if color is None or color is seen.get(source) or not -0.1 <= age <= 1.0:
                    if not self.latest or all(now - result[0] > 2.5 for result in self.latest.values()):
                        self.state = "waiting for current frames"
                    continue
                next_pass = now + 0.5
                seen[source] = color
                image = decode_frame(detector, color)
                stamp_sec = stamp(color.header)
                observations = detector.detect(image, include_face=face_encoder is None)
                if face_encoder:
                    identities = self.registry.snapshot()
                    for box, embedding in face_encoder.observations(image):
                        observations.append({
                            "label": "face presence", "box": box, "confidence": None,
                            "face_match": match_face(embedding, identities) if embedding else None,
                        })
                if weapon_detector:
                    observations.extend(weapon_votes.update(source, stamp_sec, weapon_detector.detect(image)))
                projection = None
                if source == "head_stereo" and observations:
                    frames = {name: min(messages, key=lambda msg: abs(stamp(msg.header) - stamp_sec), default=None)
                              for name, topic in topics.items() if name != "color"
                              for messages in [buffers[topic]]}
                    projection = stereo_projection(detector, image, {**frames, "color": color}, tf)
                results = self._assign(observations, projection, context[1], image.shape, stamp_sec, source)
                with self.lock:
                    if self.enabled.is_set() and time.monotonic() - now + max(0, age) < 2.5:
                        self.latest[source] = (now - max(0, age), context, results)
                        self.state = "active"
        except Exception as exc:
            log.exception("Optional perception stopped")
            if self.enabled.is_set():
                self.state = "error"
                self.error = str(exc)
        finally:
            self.enabled.clear()
            if executor is not None:
                executor.shutdown(timeout_sec=1)
            if node is not None:
                node.destroy_node()

    def _assign(self, observations, projection, map_name, shape, time_stamp, source="right_head"):
        grid, rooms = None, []
        if map_name and projection:
            try:
                grid = load_layer(self.maps_root, map_name, "semantic")
                rooms = load_semantic_regions(self.maps_root, map_name)
            except (FileNotFoundError, ValueError, OSError):
                pass
        result = []
        for observation in observations:
            xy = projection(observation["box"]) if projection else None
            zone = zone_at(grid, rooms, xy)
            if observation["label"] == "face presence":
                if zone["enabled"] is False:
                    continue
                room = next((item for item in rooms if item["id"] == zone["room_id"]), None)
                if self.face_id:
                    observation = {**observation, "room_access": access_result(room, observation.get("face_match"))}
            result.append({**observation, **zone, "map_xy": list(xy) if xy else None,
                           "frame_size": [shape[1], shape[0]], "source": source, "stamp": time_stamp})
        return result


def decode_frame(detector, msg):
    cv, np = detector.cv, detector.np
    if hasattr(msg, "format"):
        image = cv.imdecode(np.frombuffer(msg.data, dtype=np.uint8), cv.IMREAD_COLOR)
        if image is None:
            raise ValueError("Could not decode the compressed camera image.")
        return image
    channels = {"bgr8": 3, "rgb8": 3, "mono8": 1}.get(msg.encoding)
    if channels is None or msg.step < msg.width * (channels or 1):
        raise ValueError(f"Unsupported rectified camera encoding: {msg.encoding}")
    rows = np.frombuffer(msg.data, dtype=np.uint8).reshape(msg.height, msg.step)
    image = rows[:, :msg.width * channels].reshape(msg.height, msg.width, channels)
    if msg.encoding == "rgb8":
        return cv.cvtColor(image, cv.COLOR_RGB2BGR)
    if msg.encoding == "mono8":
        return cv.cvtColor(image, cv.COLOR_GRAY2BGR)
    return image


def stereo_projection(detector, image, frames, tf):
    """Compute depth from timestamp-aligned rectified stereo and transform the observed point."""
    from rclpy.time import Time
    from tf2_ros import TransformException

    left = frames["color"]
    right, li, ri = (frames.get(key) for key in ("right", "left_info", "right_info"))
    if any(msg is None or abs(stamp(left.header) - stamp(msg.header)) > 0.025 for msg in (right, li, ri)):
        return None
    if li.header.frame_id != left.header.frame_id or ri.header.frame_id != right.header.frame_id:
        return None
    if (li.width, li.height) != (left.width, left.height) or (ri.width, ri.height) != (right.width, right.height):
        return None
    fx, fy, cx, cy = li.p[0], li.p[5], li.p[2], li.p[6]
    baseline = abs(ri.p[3] / ri.p[0]) if ri.p[0] else 0
    if min(fx, fy) <= 0 or not 0.01 <= baseline <= 0.4:
        return None
    try:
        frame_time = Time.from_msg(left.header.stamp)
        transform = tf.lookup_transform("map", left.header.frame_id, frame_time).transform
    except TransformException:
        return None
    cv, np = detector.cv, detector.np
    right_image = decode_frame(detector, right)
    if image.shape != right_image.shape:
        return None
    scale = min(1.0, 640 / image.shape[1])
    size = (round(image.shape[1] * scale), round(image.shape[0] * scale))
    l_gray, r_gray = (cv.resize(cv.cvtColor(frame, cv.COLOR_BGR2GRAY), size) for frame in (image, right_image))
    disparity = cv.StereoSGBM_create(minDisparity=0, numDisparities=96, blockSize=5, uniquenessRatio=12,
                                      speckleWindowSize=60, speckleRange=2, disp12MaxDiff=1).compute(l_gray, r_gray) / 16

    def project(box):
        x0, y0, x1, y1 = box
        u, v = (x1 + x0) / 2, (y1 + y0) / 2
        ix, iy = round(u * scale), round(v * scale)
        patch = disparity[max(0, iy - 4):iy + 5, max(0, ix - 4):ix + 5]
        good = patch[np.isfinite(patch) & (patch > 1.5)]
        if good.size < 20 or good.size < patch.size * 0.55:
            return None
        depth = fx * scale * baseline / good
        low, z, high = np.percentile(depth, (25, 50, 75))
        if not (0.25 < z < 6) or high - low > 0.20:
            return None
        return rotate_translate(((u - cx) * z / fx, (v - cy) * z / fy, z), transform)

    return project
