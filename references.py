import argparse
import json
import uuid
from pathlib import Path

from core import TARGET_LABELS, save_json

ROOT = Path(__file__).resolve().parent


def reference_index_path(root):
    return root / "references" / "index.json"


def load_references(root):
    index_path = reference_index_path(root)
    if not index_path.exists():
        return []
    records = json.loads(index_path.read_text(encoding="utf-8"))
    labels_by_name = {}
    for record in records:
        name = record.get("name", "").strip()
        label = record.get("label")
        if not name or label not in TARGET_LABELS | {"background"}:
            raise ValueError("Invalid reference name or label")
        if name in labels_by_name and labels_by_name[name] != label:
            raise ValueError("References with the same name must have the same label")
        labels_by_name[name] = label
        image_path = (index_path.parent / record["file"]).resolve()
        if not image_path.is_relative_to(index_path.parent.resolve()) or not image_path.is_file():
            raise ValueError(f"Missing or invalid reference image: {record['file']}")
    return records


def add_reference_image(root, image, name, label):
    from PIL import ImageOps

    records = load_references(root)
    if any(record["name"] == name and record["label"] != label for record in records):
        raise ValueError("Use one label for all photos with the same name")
    reference_folder = root / "references"
    reference_folder.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}.jpg"
    ImageOps.exif_transpose(image).convert("RGB").save(reference_folder / filename, quality=95)
    records.append({"name": name, "label": label, "file": filename})
    save_json(reference_folder / "index.json", records)


def add_references(name, label, image_paths, use_whole_image):
    if not name.strip():
        raise ValueError("Reference name cannot be empty")
    if image_paths is None:
        import tkinter as tk
        from tkinter import filedialog

        window = tk.Tk()
        window.withdraw()
        selected_paths = filedialog.askopenfilenames(
            title="Select reference photos",
            filetypes=[("Images", "*.jpg *.jpeg *.png *.webp *.bmp")]
        )
        window.destroy()
        image_paths = [Path(path) for path in selected_paths]
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    saved_count = 0
    for image_path in image_paths:
        with Image.open(image_path) as source_image:
            image = ImageOps.exif_transpose(source_image).convert("RGB")
        if not use_whole_image:
            preview = image.copy()
            preview.thumbnail((1100, 750))
            box = cv2.selectROI(
                "Draw around the object; Enter saves; C or Esc skips",
                np.asarray(preview)[:, :, ::-1].copy(),
                showCrosshair=True
            )
            cv2.destroyAllWindows()
            x, y, width, height = box
            if width == 0 or height == 0:
                continue
            horizontal_scale = image.width / preview.width
            vertical_scale = image.height / preview.height
            image = image.crop((
                int(x * horizontal_scale),
                int(y * vertical_scale),
                int((x + width) * horizontal_scale),
                int((y + height) * vertical_scale)
            ))
        add_reference_image(ROOT, image, name.strip(), label)
        saved_count += 1
        print(f"Added {image_path.name} as {name.strip()} ({label})")
    print(f"Saved {saved_count} reference photos. Restart the detector to load them.")


def reference_decision(records, similarities, settings):
    best_by_name = {}
    for record, similarity in zip(records, similarities):
        name = record["name"]
        if name not in best_by_name or similarity > best_by_name[name][1]:
            best_by_name[name] = (record, float(similarity))
    if not best_by_name:
        return None
    ranking = sorted(best_by_name.values(), key=lambda item: item[1], reverse=True)
    record, similarity = ranking[0]
    margin = similarity - ranking[1][1] if len(ranking) > 1 else None
    strong_match = (
        similarity >= settings["reference_min_similarity"]
        and (margin is None or margin >= settings["reference_min_margin"])
    )
    if strong_match and record["label"] in TARGET_LABELS:
        decision = "accepted"
    elif strong_match:
        decision = "rejected"
    else:
        decision = "uncertain"
    return {
        "label": record["label"],
        "decision": decision,
        "similarity": None,
        "margin": None,
        "route": "reference",
        "reference_name": record["name"],
        "reference_similarity": similarity,
        "reference_margin": margin
    }


def select_recognition(text_result, reference_result, recognition_mode):
    if recognition_mode == "text":
        return text_result
    if recognition_mode == "reference":
        return reference_result or {
            "label": "unknown", "decision": "uncertain", "similarity": None,
            "margin": None, "route": "reference"
        }
    if reference_result and reference_result["decision"] in {"accepted", "rejected"}:
        return {**reference_result, "text_result": text_result}
    return text_result


def main():
    parser = argparse.ArgumentParser(description="Add labeled reference photos for detector v5.2")
    parser.add_argument("--name", required=True)
    parser.add_argument("--label", choices=sorted(TARGET_LABELS | {"background"}), default="toy_gun")
    parser.add_argument("--images", nargs="+", type=Path)
    parser.add_argument("--whole-image", action="store_true")
    arguments = parser.parse_args()
    add_references(arguments.name, arguments.label, arguments.images, arguments.whole_image)


if __name__ == "__main__":
    main()
