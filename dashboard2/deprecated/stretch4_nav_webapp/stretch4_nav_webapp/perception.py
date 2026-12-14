"""Optional, passive presence and object observations from Stretch camera topics."""

import logging
import math
import os
from collections import deque
from pathlib import Path
import threading
import time

from .maps_api import load_layer, load_semantic_regions
from .face_access import FaceEncoder, access_result, face_model_paths, match_face
from .weapon_detection import ConfirmedWeapons, WeaponDetector, bundle_path
from .landmarks import Landmarks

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


def upright_image(cv, frame, source):
    height, width = frame.shape[:2]
    if source in {"right_head", "center_head"}:
        return cv.rotate(frame, cv.ROTATE_90_CLOCKWISE), lambda b: [b[1], height - b[2], b[3], height - b[0]]
    if source == "left_head":
        return cv.rotate(frame, cv.ROTATE_90_COUNTERCLOCKWISE), lambda b: [width - b[3], b[0], width - b[1], b[2]]
    return frame, lambda box: box


class CpuDetectors:
    def __init__(self, model_path=None, size=416):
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
        self.size = size
        if model_path:
            if not Path(model_path).is_file() or Path(model_path).suffix not in {".onnx", ".pt"}:
                raise RuntimeError("Configure a local .onnx or .pt object model file.")
            os.environ.setdefault("YOLO_AUTOINSTALL", "false")
            from ultralytics import YOLO

            self.objects = YOLO(model_path)

    def detect(self, image, confidence=0.35, include_face=True):
        observations = self._face_observations(image) if include_face else []
        if self.objects is not None:
            prediction = self.objects.predict(image, conf=confidence, device="cpu", imgsz=self.size, max_det=50, verbose=False)[0]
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
        self.landmarks = Landmarks(maps_root)
        self.lanes = {}
        self.inference_ms = {}
        self.recent_frames = {}
        self.latest = {}
        self.state = "off"
        self.sources = ()
        self.face_id = False
        self.weapon_alerts = False
        self.presentation_prop = False

    def start(self, sources, face_id=False, weapon_alerts=False, presentation_prop=False):
        with self.lock:
            selection = tuple(dict.fromkeys([sources] if isinstance(sources, str) else sources))
            if not selection or any(source not in SOURCES for source in selection):
                raise ValueError("Select at least one supported camera.")
            if self.thread and self.thread.is_alive():
                if self.enabled.is_set() and (self.sources, self.face_id, self.weapon_alerts, self.presentation_prop) == (selection, face_id, weapon_alerts, presentation_prop):
                    return self.status()
                raise RuntimeError("Stop detection before changing cameras or detection options.")
            if face_id and (self.registry is None or not all(face_model_paths())):
                raise RuntimeError("Configure the local face models before enabling Face ID.")
            if weapon_alerts and bundle_path() is None:
                raise RuntimeError("Configure the supplied weapon bundle before enabling weapon alerts.")
            self.sources = selection
            self.face_id = face_id
            self.weapon_alerts = weapon_alerts
            self.presentation_prop = presentation_prop
            self.state = "starting"
            self.latest.clear()
            self.recent_frames.clear()
            self.error = None
            self.model = os.environ.get("STRETCH_DETECTOR_WEIGHTS")
            self.extra_model = os.environ.get("STRETCH_DETECTOR_EXTRA_WEIGHTS")
            self.lanes.clear()
            self.inference_ms.clear()
            self.topics = {}
            self.enabled.set()
            self.thread = threading.Thread(target=self._run, daemon=True, name="stretch-perception")
            self.thread.start()
            return self.status()

    def stop(self):
        with self.lock:
            self.enabled.clear()
            self.latest.clear()
            self.recent_frames.clear()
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
                    "object_model": bool(getattr(self, "model", None) or getattr(self, "extra_model", None)),
                    "object_model_configured": bool(os.environ.get("STRETCH_DETECTOR_WEIGHTS") or
                                                    os.environ.get("STRETCH_DETECTOR_EXTRA_WEIGHTS")),
                    "face_id": self.face_id, "weapon_alerts": self.weapon_alerts,
                    "face_models_configured": all(face_model_paths()), "weapon_bundle_configured": bundle_path() is not None,
                    "inference_ms": dict(self.inference_ms), "workers": dict(self.lanes),
                    "observations": observations}

    def enrollment_frame(self, source):
        if source not in SOURCES:
            raise ValueError("Select a supported camera.")
        with self.lock:
            frame = self.recent_frames.get(source)
        if frame is None or time.monotonic() - frame[0] > 2.0:
            raise RuntimeError("Start a detection scan for this camera and wait for current video.")
        decoder = CpuDetectors()
        image, _ = upright_image(decoder.cv, decode_frame(decoder, frame[1]), source)
        size = max(image.shape[:2])
        if size > 1280:
            image = decoder.cv.resize(image, None, fx=1280 / size, fy=1280 / size)
        ok, jpg = decoder.cv.imencode(".jpg", image)
        if not ok:
            raise RuntimeError("Could not encode the enrollment frame.")
        return jpg.tobytes()

    def _run(self):
        node = executor = spinner = None
        try:
            import rclpy
            from rclpy.executors import SingleThreadedExecutor
            from rclpy.qos import qos_profile_sensor_data
            from sensor_msgs.msg import CameraInfo, CompressedImage, Image
            from tf2_ros import Buffer, TransformListener

            if not rclpy.ok():
                rclpy.init(args=None)
            node = rclpy.create_node("stretch_dashboard_perception")
            tf = Buffer()
            listener = TransformListener(tf, node, spin_thread=False)
            feeds = {key: topic for source in self.sources for key, topic in SOURCES[source].items()
                     if key != "color"}
            feeds.update({source: SOURCES[source]["color"] for source in self.sources})
            buffers = {topic: deque(maxlen=8 if "/stereo/" in topic else 1) for topic in feeds.values()}
            def receive(msg, key, topic):
                buffers[topic].append(msg)
                if key in self.sources:
                    with self.lock:
                        if self.enabled.is_set():
                            self.recent_frames[key] = time.monotonic(), msg

            for key, topic in feeds.items():
                msg_type = CameraInfo if key.endswith("_info") else (CompressedImage if topic.endswith("/compressed") else Image)
                node.create_subscription(msg_type, topic, lambda msg, k=key, t=topic: receive(msg, k, t),
                                         qos_profile_sensor_data)
            executor = SingleThreadedExecutor()
            executor.add_node(node)
            spinner = threading.Thread(target=executor.spin, daemon=True, name="perception-ros")
            spinner.start()
            lanes = {"faces": self._face_inference}
            if self.model or self.extra_model:
                lanes["objects"] = self._object_inference
            if self.weapon_alerts:
                lanes["weapon review"] = self._weapon_inference
            workers = [threading.Thread(target=self._process_frames, args=(name, infer, node, buffers, tf),
                                        daemon=True, name=f"perception-{name}") for name, infer in lanes.items()]
            for worker in workers:
                worker.start()
            while self.enabled.is_set() and any(worker.is_alive() for worker in workers):
                self.topics = {topic: node.count_publishers(topic) for topic in buffers}
                if self.robot_context() is None:
                    self.stop()
                    break
                with self.lock:
                    now = time.monotonic()
                    self.state = ("active" if any(now - item[0] < 2.5 for item in self.latest.values())
                                  else "starting models" if len(self.lanes) < len(lanes)
                                  else "waiting for current frames")
                time.sleep(0.15)
            for worker in workers:
                worker.join()
            if self.enabled.is_set():
                self.state = "error"
                self.error = "Camera detection workers exited. Check their status and the API log."
        except Exception as exc:
            log.exception("Optional perception stopped")
            if self.enabled.is_set():
                self.state = "error"
                self.error = str(exc)
        finally:
            self.enabled.clear()
            if executor is not None:
                executor.shutdown(timeout_sec=1)
            if spinner is not None:
                spinner.join(timeout=1)
            if node is not None:
                node.destroy_node()

    def _face_inference(self):
        decoder = CpuDetectors()
        encoder = FaceEncoder(recognize=self.face_id) if face_model_paths()[0] else None

        def detect(image, _source, _stamp):
            if encoder is None:
                return [dict(item, kind="face") for item in decoder.detect(image)]
            identities = self.registry.snapshot() if self.face_id else ()
            return [{"label": "face presence", "kind": "face", "box": box, "confidence": None,
                     "face_match": match_face(embedding, identities) if embedding else None}
                    for box, embedding in encoder.observations(image)]

        return decoder, detect

    def _object_inference(self):
        models = [CpuDetectors(path, size) for path, size in
                  ((self.model, 640), (self.extra_model, 640)) if path]
        counters = {source: 0 for source in self.sources}

        def detect(image, source, _stamp):
            index = counters[source]
            counters[source] = (index + 1) % len(models)
            observations = models[index].detect(image, include_face=False)
            return [dict(item, kind="object") for item in observations]

        return models[0], detect

    def _weapon_inference(self):
        decoder = CpuDetectors()
        detector = WeaponDetector(bundle_path(), presentation_prop=self.presentation_prop)
        votes = ConfirmedWeapons(max_gap=max(3.0, 0.75 * len(self.sources)))
        return decoder, lambda image, source, observed_at: votes.update(source, observed_at, detector.detect(image))

    def _process_frames(self, lane, inference, node, buffers, tf):
        try:
            decoder, detect = inference()
            self.lanes[lane] = "Ready"
            seen = {}
            while self.enabled.is_set():
                context = self.robot_context()
                if context is None:
                    return
                worked = False
                for source in self.sources:
                    if not self.enabled.is_set():
                        return
                    topics = SOURCES[source]
                    color = tuple(buffers[topics["color"]])
                    if not color:
                        continue
                    color = color[-2] if len(color) > 1 and source == "head_stereo" else color[-1]
                    observed_at = stamp(color.header)
                    age = node.get_clock().now().nanoseconds / 1e9 - observed_at
                    if observed_at <= seen.get(source, -math.inf) or not -0.1 <= age <= 1.0:
                        continue
                    seen[source] = observed_at
                    started = time.monotonic()
                    worked = True
                    try:
                        image = decode_frame(decoder, color)
                    except ValueError:
                        continue
                    upright, restore = upright_image(decoder.cv, image, source)
                    observations = [dict(item, box=restore(item["box"]))
                                    for item in detect(upright, source, observed_at)]
                    project = None
                    if source == "head_stereo" and observations:
                        frames = {name: min(tuple(buffers[topic]),
                                            key=lambda msg: abs(stamp(msg.header) - observed_at), default=None)
                                  for name, topic in topics.items() if name != "color"}
                        project = stereo_projection(decoder, image, {**frames, "color": color}, tf)
                    results = self._assign(observations, project, context[1], image.shape, observed_at, source)
                    elapsed = time.monotonic() - started
                    with self.lock:
                        if self.enabled.is_set() and self.robot_context() == context and elapsed + max(0, age) < 2.5:
                            self.latest[lane, source] = (started - max(0, age), context, results)
                            self.inference_ms[lane] = round(elapsed * 1000)
                            if lane == "objects" and context[1] and project:
                                self.landmarks.observe(context[1], results, observed_at)
                time.sleep(0.05 if worked else 0.10)
        except Exception as exc:
            log.exception("Perception worker %s failed", lane)
            with self.lock:
                self.lanes[lane] = f"Error: {exc}"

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
