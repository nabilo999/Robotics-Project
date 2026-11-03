import os
import threading
import time
from collections import deque

from core import Frame

class CameraStream(threading.Thread):
    def __init__(self, settings):
        super().__init__(daemon=True)
        self.settings = settings
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.current_frame = None
        self.error = ""
        self.capture_fps = 0.0

    def run(self):
        import cv2

        backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
        camera = cv2.VideoCapture(self.settings["camera_index"], backend)
        try:
            camera.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, self.settings["capture_width"])
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, self.settings["capture_height"])
            camera.set(cv2.CAP_PROP_FPS, self.settings["capture_fps"])
            camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not camera.isOpened():
                raise RuntimeError(f"Could not open camera {self.settings['camera_index']}")
            timestamps = deque(maxlen=30)
            sequence = 0
            while not self.stop_event.is_set():
                success, image = camera.read()
                if not success:
                    raise RuntimeError("Camera read failed")
                captured_at = time.monotonic()
                sequence += 1
                timestamps.append(captured_at)
                capture_fps = 0.0
                if len(timestamps) > 1:
                    capture_fps = (len(timestamps) - 1) / (timestamps[-1] - timestamps[0])
                with self.lock:
                    self.current_frame = Frame(sequence, captured_at, image)
                    self.capture_fps = capture_fps
        except Exception as error:
            with self.lock:
                self.current_frame = None
                self.error = str(error)
        finally:
            camera.release()

    def latest(self):
        with self.lock:
            return self.current_frame, self.error, self.capture_fps

    def close(self):
        self.stop_event.set()


