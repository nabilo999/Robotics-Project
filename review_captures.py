import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from core import DISPLAY_NAMES, save_json
from references import add_reference_image

ROOT = Path(__file__).resolve().parent
REFERENCE_LABELS = ("gun", "knife", "toy_gun", "background")


class CaptureReviewer:
    def __init__(self, include_reviewed=False):
        import tkinter as tk

        self.tk = tk
        self.capture_folder = ROOT / "captures"
        self.event_paths = sorted(
            self.capture_folder.glob("*.json"),
            key=lambda path: path.stat().st_mtime
        )
        if not include_reviewed:
            self.event_paths = [
                path for path in self.event_paths
                if "review" not in json.loads(path.read_text(encoding="utf-8"))
            ]
        self.position = 0
        self.event = None
        self.event_path = None
        self.photo = None
        self.window = tk.Tk()
        self.window.title("Review detector captures")
        self.window.geometry("1100x850")
        self.window.minsize(850, 700)
        self.window.protocol("WM_DELETE_WINDOW", self.window.destroy)
        self.progress_text = tk.StringVar()
        self.prediction_text = tk.StringVar()
        self.correct_value = tk.StringVar()
        self.object_name = tk.StringVar()
        self.reference_label = tk.StringVar(value="background")
        self.use_reference = tk.BooleanVar(value=True)
        self.message_text = tk.StringVar()
        self.build_interface()
        self.load_current()

    def build_interface(self):
        tk = self.tk
        tk.Label(
            self.window, text="Review detector captures",
            font=("Arial", 20, "bold"), padx=16, pady=12
        ).pack()
        tk.Label(self.window, textvariable=self.progress_text).pack()
        self.image_label = tk.Label(self.window, bg="black", fg="white")
        self.image_label.pack(fill="both", expand=True, padx=16, pady=12)
        form = tk.Frame(self.window, padx=16, pady=8)
        form.pack(fill="x")
        tk.Label(
            form, textvariable=self.prediction_text, justify="left",
            anchor="w", font=("Consolas", 10)
        ).grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        tk.Label(form, text="Was the detection correct?").grid(row=1, column=0, sticky="w")
        tk.Radiobutton(
            form, text="Yes", variable=self.correct_value, value="yes",
            command=self.answer_changed
        ).grid(row=1, column=1, sticky="w")
        tk.Radiobutton(
            form, text="No", variable=self.correct_value, value="no",
            command=self.answer_changed
        ).grid(row=1, column=2, sticky="w")
        tk.Label(form, text="What object is actually shown?").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.name_entry = tk.Entry(form, textvariable=self.object_name, width=40)
        self.name_entry.grid(row=2, column=1, columnspan=3, sticky="ew", pady=(8, 0))
        tk.Label(form, text="Learning category").grid(row=3, column=0, sticky="w", pady=(8, 0))
        tk.OptionMenu(form, self.reference_label, *REFERENCE_LABELS).grid(row=3, column=1, sticky="w", pady=(8, 0))
        tk.Checkbutton(
            form, text="Add this clean crop as a learning reference",
            variable=self.use_reference
        ).grid(row=3, column=2, columnspan=2, sticky="w", pady=(8, 0))
        form.grid_columnconfigure(3, weight=1)
        tk.Label(
            self.window, textvariable=self.message_text, fg="#b00020",
            padx=16, anchor="w"
        ).pack(fill="x")
        controls = tk.Frame(self.window, padx=16, pady=14)
        controls.pack(fill="x")
        tk.Button(controls, text="Skip", command=self.skip).pack(side="left")
        tk.Button(
            controls, text="Save review and continue",
            command=self.save_review
        ).pack(side="right")

    def answer_changed(self):
        if not self.event:
            return
        if self.correct_value.get() == "yes":
            predicted_label = self.event.get("label", "background")
            self.reference_label.set(predicted_label if predicted_label in REFERENCE_LABELS else "background")
        else:
            self.reference_label.set("background")
        self.name_entry.focus_set()

    def event_image_path(self, key, fallback_suffix):
        stored_name = self.event.get(key)
        if stored_name:
            stored_path = Path(stored_name)
            if stored_path.is_absolute() and stored_path.exists():
                return stored_path
            local_path = self.event_path.parent / stored_path.name
            if local_path.exists():
                return local_path
        return self.event_path.with_name(self.event_path.stem + fallback_suffix)

    def load_current(self):
        from PIL import Image, ImageOps, ImageTk

        if not self.event_paths:
            self.progress_text.set("No captures are waiting for review.")
            self.prediction_text.set("Run the detector and wait for an alert first.")
            self.image_label.configure(image="", text="No captures")
            return
        if self.position >= len(self.event_paths):
            self.progress_text.set("Review complete")
            self.prediction_text.set("Restart the detector to load newly added references.")
            self.image_label.configure(image="", text="All captures reviewed")
            return
        self.event_path = self.event_paths[self.position]
        self.event = json.loads(self.event_path.read_text(encoding="utf-8"))
        snapshot_path = self.event_image_path("snapshot", ".jpg")
        if not snapshot_path.is_file():
            self.message_text.set(f"Missing screenshot: {snapshot_path.name}")
            self.skip()
            return
        with Image.open(snapshot_path) as source_image:
            image = ImageOps.exif_transpose(source_image).convert("RGB")
            image.thumbnail((1040, 500))
            self.photo = ImageTk.PhotoImage(image)
        self.image_label.configure(image=self.photo, text="")
        verification = self.event.get("verification") or {}
        details = [
            f"Predicted: {DISPLAY_NAMES.get(self.event.get('label'), self.event.get('label'))}",
            f"YOLO score: {self.event.get('model_score', 0):.3f}"
        ]
        if verification.get("similarity") is not None:
            details.append(f"Text similarity: {verification['similarity']:.3f}")
        if verification.get("reference_similarity") is not None:
            details.append(f"Reference similarity: {verification['reference_similarity']:.3f}")
            details.append(f"Matched reference: {verification['reference_name']}")
        self.prediction_text.set("\n".join(details))
        self.progress_text.set(f"Capture {self.position + 1} of {len(self.event_paths)}")
        self.correct_value.set("")
        self.object_name.set("")
        self.reference_label.set("background")
        self.use_reference.set(True)
        self.message_text.set("")
        self.name_entry.focus_set()

    def save_review(self):
        from PIL import Image, ImageOps
        from tkinter import messagebox

        correct_answer = self.correct_value.get()
        actual_object = self.object_name.get().strip()
        actual_label = self.reference_label.get()
        if correct_answer not in {"yes", "no"}:
            self.message_text.set("Choose whether the detection was correct.")
            return
        if not actual_object:
            self.message_text.set("Enter what the object actually was.")
            return
        if actual_label not in REFERENCE_LABELS:
            self.message_text.set("Choose a valid learning category.")
            return
        reference_file = None
        if self.use_reference.get():
            crop_path = self.event_image_path("reference_crop", "_crop.jpg")
            if not crop_path.is_file():
                self.message_text.set("This capture has no clean crop to use as a reference.")
                return
            try:
                with Image.open(crop_path) as source_image:
                    image = ImageOps.exif_transpose(source_image).convert("RGB")
                    add_reference_image(ROOT, image, actual_object, actual_label)
                reference_file = crop_path.name
            except Exception as error:
                messagebox.showerror("Could not add reference", str(error))
                return
        self.event["review"] = {
            "reviewed_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "detection_correct": correct_answer == "yes",
            "actual_object": actual_object,
            "reference_label": actual_label,
            "added_as_reference": self.use_reference.get(),
            "source_crop": reference_file
        }
        save_json(self.event_path, self.event)
        self.position += 1
        self.load_current()

    def skip(self):
        if self.position < len(self.event_paths):
            self.position += 1
        self.load_current()

    def run(self):
        self.window.mainloop()


def main():
    parser = argparse.ArgumentParser(description="Review v5.2 captures and add learning references")
    parser.add_argument("--all", action="store_true")
    arguments = parser.parse_args()
    CaptureReviewer(include_reviewed=arguments.all).run()


if __name__ == "__main__":
    main()
