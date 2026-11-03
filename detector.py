import argparse
import queue
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from camera import CameraStream
from core import DISPLAY_NAMES, DetectionResult, create_event, load_settings, output_folder, save_json
from model import YoloDetector, annotate, clip_weight_path, yolo_weight_path
from tracking import TrackManager
from verifier import CropVerifier

ROOT = Path(__file__).resolve().parent

class DetectorRuntime:
    def __init__(self, settings):
        self.settings = settings
        self.stop_event = threading.Event()
        self.lock = threading.Lock()
        self.messages = queue.Queue()
        self.write_jobs = queue.Queue(maxsize=16)
        self.camera = CameraStream(settings)
        self.track_manager = TrackManager(settings)
        self.latest_detection_result = None
        self.detector_ready = threading.Event()
        self.detector_thread = None
        self.verifier_thread = None
        self.writer_thread = threading.Thread(target=self.write_events, daemon=True)
        self.model_information = {}
        self.verification_information = {"ready": False, "fps": 0.0, "ms": 0.0}

    def notify(self, message):
        self.messages.put(("status", message))

    def start(self, camera_only=False):
        self.writer_thread.start()
        self.camera.start()
        if camera_only:
            return
        self.detector_thread = threading.Thread(target=self.detect, daemon=True)
        self.detector_thread.start()
        if self.settings["mode"] == "verified":
            self.verifier_thread = threading.Thread(target=self.verify, daemon=True)
            self.verifier_thread.start()

    def detect(self):
        try:
            deadline = time.monotonic() + self.settings["camera_timeout"]
            frame = None
            while not self.stop_event.is_set() and time.monotonic() < deadline:
                frame, error, _ = self.camera.latest()
                if error:
                    raise RuntimeError(error)
                if frame is not None:
                    break
                self.stop_event.wait(0.02)
            if frame is None:
                raise RuntimeError("Timed out waiting for the camera")
            detector = YoloDetector(self.settings, self.notify)
            self.model_information = {"backend": detector.backend, "device": detector.device}
            self.detector_ready.set()
            completed_times = deque(maxlen=30)
            last_sequence = -1
            while not self.stop_event.is_set():
                frame, error, _ = self.camera.latest()
                if error:
                    raise RuntimeError(error)
                if frame is None or frame.sequence == last_sequence:
                    self.stop_event.wait(0.005)
                    continue
                last_sequence = frame.sequence
                started_at = time.monotonic()
                detections = detector.predict(frame.image)
                finished_at = time.monotonic()
                current_frame, error, _ = self.camera.latest()
                if error or current_frame is None:
                    raise RuntimeError(error or "Camera stopped during detection")
                completed_times.append(finished_at)
                detection_fps = 0.0
                if len(completed_times) > 1:
                    detection_fps = (len(completed_times) - 1) / (completed_times[-1] - completed_times[0])
                with self.lock:
                    tracked = self.track_manager.update(frame, detections)
                    if self.settings["mode"] == "yolo":
                        for detection in tracked:
                            detection["state"] = "accepted" if detection["score"] >= self.settings["alert_confidence"] else "pending"
                            if detection["state"] == "accepted":
                                track = self.track_manager.tracks[detection["track_id"]]
                                if not track.alerted and detection["label"] in self.settings["alert_labels"]:
                                    self.emit_alert(detection, frame)
                    self.latest_detection_result = DetectionResult(
                        frame, tracked, (finished_at - started_at) * 1000, detection_fps
                    )
        except Exception as error:
            with self.lock:
                self.latest_detection_result = None
                self.track_manager.tracks.clear()
            self.messages.put(("error", f"Detection stopped: {error}"))

    def verify(self):
        try:
            while not self.detector_ready.wait(0.05):
                if self.stop_event.is_set() or (self.detector_thread and not self.detector_thread.is_alive()):
                    return
            verifier = CropVerifier(self.settings, self.notify)
            with self.lock:
                self.verification_information["ready"] = True
                self.model_information["verification_device"] = verifier.device
            completed_times = deque(maxlen=30)
            next_start = 0.0
            while not self.stop_event.is_set():
                current_time = time.monotonic()
                if current_time < next_start:
                    self.stop_event.wait(min(next_start - current_time, 0.05))
                    continue
                with self.lock:
                    source_result = self.latest_detection_result
                    candidate = self.track_manager.select_candidate(source_result, current_time)
                if candidate is None:
                    self.stop_event.wait(0.01)
                    continue
                next_start = current_time + 1 / self.settings["verification_hz"]
                verification = verifier.predict(source_result.frame.image, candidate["box"])
                finished_at = time.monotonic()
                current_frame, error, _ = self.camera.latest()
                if error or current_frame is None:
                    raise RuntimeError(error or "Camera stopped during verification")
                completed_times.append(finished_at)
                verification_fps = 0.0
                if len(completed_times) > 1:
                    verification_fps = (len(completed_times) - 1) / (completed_times[-1] - completed_times[0])
                with self.lock:
                    self.verification_information.update({
                        "fps": verification_fps,
                        "ms": verification["ms"]
                    })
                    if self.latest_detection_result is None:
                        continue
                    alert = self.track_manager.complete_verification(
                        candidate,
                        source_result.frame,
                        verification,
                        finished_at,
                        self.latest_detection_result.frame.sequence
                    )
                    if alert:
                        self.emit_alert(alert, source_result.frame)
        except Exception as error:
            with self.lock:
                self.verification_information["ready"] = False
                for track in self.track_manager.tracks.values():
                    track.verification = {}
            self.messages.put(("error", f"Verification stopped; no new verified alerts: {error}"))

    def emit_alert(self, detection, frame):
        event = create_event(self.settings, detection, frame)
        event.update(self.model_information)
        try:
            self.write_jobs.put_nowait((event, frame.image, [detection], True))
            self.track_manager.mark_alerted(detection["track_id"])
        except queue.Full:
            self.messages.put(("error", "Event queue full; the alert can retry"))

    def save_current_frame(self):
        frame, error, _ = self.camera.latest()
        if error or frame is None:
            self.messages.put(("error", error or "No frame is available"))
            return
        event = create_event(self.settings, {"label": "sample", "score": 0.0}, frame)
        with self.lock:
            result = self.latest_detection_result
            detections = result.detections if result and result.frame.sequence == frame.sequence else []
        event.update({"status": "sample", "detections": detections})
        try:
            self.write_jobs.put_nowait((event, frame.image, [], False))
        except queue.Full:
            self.messages.put(("error", "Event queue full; sample was not saved"))

    def display_result(self):
        with self.lock:
            result = self.latest_detection_result
            if result is None:
                return None
            detections = self.track_manager.display_detections(result.detections, time.monotonic())
            return DetectionResult(result.frame, detections, result.inference_ms, result.detection_fps)

    def write_events(self):
        while True:
            job = self.write_jobs.get()
            try:
                if job is None:
                    return
                event, image, detections, show_alert = job
                folder = output_folder(self.settings)
                if not show_alert:
                    folder = folder / "samples"
                folder.mkdir(parents=True, exist_ok=True)
                json_path = folder / f"{event['id']}.json"
                import cv2

                saved_image = annotate(image, detections, self.settings) if show_alert else image
                success, encoded = cv2.imencode(".jpg", saved_image)
                if not success:
                    raise RuntimeError("JPEG encoding failed")
                image_path = json_path.with_suffix(".jpg")
                image_path.write_bytes(encoded.tobytes())
                event["snapshot"] = image_path.name
                if show_alert and detections:
                    image_height, image_width = image.shape[:2]
                    x1, y1, x2, y2 = detections[0]["box"]
                    horizontal_padding = (x2 - x1) * self.settings["crop_padding"]
                    vertical_padding = (y2 - y1) * self.settings["crop_padding"]
                    left = max(0, int(x1 - horizontal_padding))
                    top = max(0, int(y1 - vertical_padding))
                    right = min(image_width, int(x2 + horizontal_padding))
                    bottom = min(image_height, int(y2 + vertical_padding))
                    clean_crop = image[top:bottom, left:right]
                    if clean_crop.size:
                        crop_success, crop_bytes = cv2.imencode(".jpg", clean_crop)
                        if not crop_success:
                            raise RuntimeError("Reference crop encoding failed")
                        crop_path = folder / f"{event['id']}_crop.jpg"
                        crop_path.write_bytes(crop_bytes.tobytes())
                        event["reference_crop"] = crop_path.name
                save_json(json_path, event)
                if show_alert:
                    self.messages.put(("alert", (event, json_path)))
                else:
                    self.messages.put(("status", f"Saved raw sample: {image_path}"))
            except Exception as error:
                self.messages.put(("error", f"Could not save event: {error}"))
            finally:
                self.write_jobs.task_done()

    def close(self):
        self.stop_event.set()
        self.camera.close()
        if self.detector_thread:
            self.detector_thread.join(timeout=2)
        if self.verifier_thread:
            self.verifier_thread.join(timeout=2)
        if self.camera.is_alive():
            self.camera.join(timeout=1)
        if self.writer_thread.is_alive():
            try:
                self.write_jobs.put(None, timeout=1)
                self.writer_thread.join(timeout=3)
            except queue.Full:
                pass


class DesktopWindow:
    def __init__(self, runtime):
        import tkinter as tk

        self.runtime = runtime
        self.window = tk.Tk()
        self.window.title("Object Detector v5.2")
        self.window.geometry("1100x800")
        self.window.minsize(800, 600)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.image_label = tk.Label(self.window, bg="black", text="Waiting for camera...", fg="white")
        self.image_label.pack(fill="both", expand=True)
        self.status_text = tk.StringVar(value="Starting...")
        self.metrics_text = tk.StringVar(value="")
        tk.Label(self.window, textvariable=self.status_text, anchor="w", padx=10, pady=5).pack(fill="x")
        tk.Label(self.window, textvariable=self.metrics_text, anchor="w", padx=10, pady=5).pack(fill="x")
        controls = tk.Frame(self.window, padx=10, pady=10)
        controls.pack(fill="x")
        tk.Button(controls, text="Save raw frame (S)", command=self.runtime.save_current_frame).pack(side="left")
        tk.Button(controls, text="Close", command=self.close).pack(side="right")
        self.window.bind("s", lambda event: self.runtime.save_current_frame())
        self.window.bind("S", lambda event: self.runtime.save_current_frame())
        self.photo = None
        self.preview_times = deque(maxlen=30)
        self.closed = False

    def show_alert(self, event, json_path):
        import tkinter as tk

        popup = tk.Toplevel(self.window)
        popup.title("Detector alert")
        popup.configure(bg="#ff9f1c")
        popup.resizable(False, False)
        label = DISPLAY_NAMES.get(event["label"], event["label"])
        verification = event.get("verification") or {}
        details = [f"YOLO score: {event['model_score']:.2f}"]
        if verification.get("similarity") is not None:
            details.append(f"Text similarity: {verification['similarity']:.2f}")
        if verification.get("reference_similarity") is not None:
            details.append(f"Reference similarity: {verification['reference_similarity']:.2f}")
            details.append(f"Reference: {verification['reference_name']}")
        message = f"{label} detected\n" + "\n".join(details) + "\n\nDemonstration alert"
        tk.Label(
            popup, text=message, bg="#ff9f1c", font=("Arial", 18, "bold"),
            padx=25, pady=20
        ).pack()

        def acknowledge():
            event["status"] = "acknowledged"
            event["acknowledged_at"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
            save_json(json_path, event)
            popup.destroy()

        tk.Button(popup, text="Acknowledge", command=acknowledge).pack(pady=(0, 18))

    def update(self):
        if self.closed:
            return
        import cv2
        from PIL import Image, ImageTk

        while True:
            try:
                message_type, message = self.runtime.messages.get_nowait()
            except queue.Empty:
                break
            if message_type == "alert":
                self.show_alert(*message)
            else:
                self.status_text.set(str(message))
        frame, camera_error, capture_fps = self.runtime.camera.latest()
        result = self.runtime.display_result()
        if camera_error:
            self.status_text.set(camera_error)
        selected_image = frame.image if frame is not None else None
        selected_detections = []
        if result is not None:
            if self.runtime.settings["view"] == "analyzed":
                selected_image = result.frame.image
                selected_detections = result.detections
            elif frame is not None and time.monotonic() - result.frame.captured_at <= self.runtime.settings["overlay_seconds"]:
                selected_detections = result.detections
        if selected_image is not None:
            display_image = annotate(selected_image, selected_detections, self.runtime.settings)
            display_image = cv2.cvtColor(display_image, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(display_image)
            image.thumbnail((1060, 680))
            self.photo = ImageTk.PhotoImage(image)
            self.image_label.configure(image=self.photo, text="")
            self.preview_times.append(time.monotonic())
        preview_fps = 0.0
        if len(self.preview_times) > 1:
            preview_fps = (len(self.preview_times) - 1) / (self.preview_times[-1] - self.preview_times[0])
        detection_fps = result.detection_fps if result else 0.0
        inference_ms = result.inference_ms if result else 0.0
        verification = self.runtime.verification_information
        self.metrics_text.set(
            f"Capture {capture_fps:.1f} FPS | Preview {preview_fps:.1f} FPS | "
            f"Detection {detection_fps:.1f} FPS / {inference_ms:.0f} ms | "
            f"Verification {verification['fps']:.1f}/s / {verification['ms']:.0f} ms"
        )
        self.window.after(33, self.update)

    def run(self):
        self.update()
        self.window.mainloop()

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.runtime.close()
        self.window.destroy()


def evaluate_image(detector, verifier, image, settings):
    detections = detector.predict(image)
    output = []
    for detection in detections:
        item = {**detection, "state": "pending"}
        if settings["mode"] == "verified":
            verification = verifier.predict(image, detection["box"])
            item["verification"] = verification
            item["state"] = verification["decision"]
            if item["state"] == "accepted":
                item["label"] = verification["label"]
        elif detection["score"] >= settings["alert_confidence"]:
            item["state"] = "accepted"
        output.append(item)
    return output


def test_images(settings, source_path, iterations):
    import cv2

    detector = YoloDetector(settings)
    verifier = CropVerifier(settings) if settings["mode"] == "verified" else None
    source_path = Path(source_path)
    if source_path.is_dir():
        allowed_extensions = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
        image_paths = sorted(path for path in source_path.iterdir() if path.suffix.lower() in allowed_extensions)
    else:
        image_paths = [source_path]
    output_folder_path = source_path.parent / f"{source_path.stem}_results" if source_path.is_file() else source_path / "results"
    output_folder_path.mkdir(parents=True, exist_ok=True)
    summary = []
    for image_path in image_paths:
        image = cv2.imread(str(image_path))
        if image is None:
            print(f"Skipped unreadable image: {image_path}")
            continue
        durations = []
        detections = []
        for _ in range(iterations):
            started_at = time.monotonic()
            detections = evaluate_image(detector, verifier, image, settings)
            durations.append((time.monotonic() - started_at) * 1000)
        record = {
            "source": str(image_path),
            "iterations": iterations,
            "median_ms": sorted(durations)[len(durations) // 2],
            "detections": detections
        }
        summary.append(record)
        cv2.imwrite(str(output_folder_path / f"{image_path.stem}_annotated.jpg"), annotate(image, detections, settings))
        save_json(output_folder_path / f"{image_path.stem}.json", record)
        print(f"{image_path.name}: {len(detections)} candidates")
    save_json(output_folder_path / "summary.json", summary)
    print(f"Results saved to {output_folder_path}")


def build_parser():
    parser = argparse.ArgumentParser(description="Local gun, knife, and toy-blaster detector v5.2")
    parser.add_argument("--config", default=str(ROOT / "config.json"))
    parser.add_argument("--camera", type=int)
    parser.add_argument("--backend", choices=["auto", "torch", "openvino"])
    parser.add_argument("--device")
    parser.add_argument("--mode", choices=["verified", "yolo"])
    parser.add_argument("--recognition", choices=["text", "reference", "both"])
    parser.add_argument("--verification-device")
    parser.add_argument("--verification-hz", type=float)
    parser.add_argument("--cpu-threads", type=int)
    parser.add_argument("--image-size", type=int)
    parser.add_argument("--view", choices=["live", "analyzed"])
    parser.add_argument("--camera-only", action="store_true")
    parser.add_argument("--download-models", action="store_true")
    parser.add_argument("--check-model", action="store_true")
    parser.add_argument("--image")
    parser.add_argument("--iterations", type=int, default=3)
    return parser


def main():
    parser = build_parser()
    arguments = parser.parse_args()
    if arguments.iterations < 1:
        parser.error("--iterations must be positive")
    overrides = {
        "camera_index": arguments.camera,
        "backend": arguments.backend,
        "device": arguments.device,
        "mode": arguments.mode,
        "recognition": arguments.recognition,
        "verification_device": arguments.verification_device,
        "verification_hz": arguments.verification_hz,
        "cpu_threads": arguments.cpu_threads,
        "image_size": arguments.image_size,
        "view": arguments.view
    }
    settings = load_settings(arguments.config, overrides)
    if arguments.download_models:
        yolo_weight_path(settings)
        clip_weight_path(settings)
        print("Both model files are ready.")
        return
    if arguments.check_model:
        detector = YoloDetector(settings)
        verifier = CropVerifier(settings) if settings["mode"] == "verified" else None
        print(f"YOLO: {detector.backend} on {detector.device}")
        if verifier:
            print(f"MobileCLIP: {verifier.device}; {len(verifier.references)} references")
        return
    if arguments.image:
        test_images(settings, arguments.image, arguments.iterations)
        return
    runtime = DetectorRuntime(settings)
    runtime.start(camera_only=arguments.camera_only)
    DesktopWindow(runtime).run()


if __name__ == "__main__":
    main()
