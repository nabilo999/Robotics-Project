import json
import os
import time

from core import TARGET_LABELS
from model import clip_weight_path
from references import load_references, reference_decision, select_recognition

def text_decision(labels, similarities, settings):
    ranking = sorted(zip(labels, similarities), key=lambda item: item[1], reverse=True)
    label, similarity = ranking[0]
    runner_up_label, runner_up_similarity = ranking[1]
    margin = similarity - runner_up_similarity
    decision = "rejected"
    if label in TARGET_LABELS:
        decision = "accepted" if (
            similarity >= settings["verification_min_similarity"]
            and margin >= settings["verification_min_margin"]
        ) else "uncertain"
    return {
        "label": label,
        "decision": decision,
        "similarity": float(similarity),
        "margin": float(margin),
        "runner_up": runner_up_label,
        "runner_up_similarity": float(runner_up_similarity),
        "route": "text"
    }


class CropVerifier:
    def __init__(self, settings, notify=print):
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
        import open_clip
        import torch
        from timm.utils import reparameterize_model

        self.settings = settings
        self.torch = torch
        device = settings["verification_device"]
        if device == "auto":
            device = "cuda:0" if torch.cuda.is_available() else "cpu"
        elif device.isdigit():
            device = f"cuda:{device}"
        self.device = device
        weight_path = clip_weight_path(settings, notify)
        notify(f"Loading MobileCLIP on {device}...")
        model, _, self.preprocess = open_clip.create_model_and_transforms(
            "MobileCLIP2-S0",
            pretrained=str(weight_path),
            device=device,
            image_mean=(0, 0, 0),
            image_std=(1, 1, 1),
            image_interpolation="bilinear",
            image_resize_mode="shortest"
        )
        model.eval()
        model = reparameterize_model(model)
        prompt_path = settings["root"] / "prompts.json"
        prompts = json.loads(prompt_path.read_text(encoding="utf-8"))
        if not TARGET_LABELS <= prompts.keys() or len(prompts) < 4:
            raise ValueError("prompts.json needs all targets and negative categories")
        tokenizer = open_clip.get_tokenizer("MobileCLIP2-S0")
        self.labels = list(prompts)
        category_features = []
        with torch.inference_mode():
            for descriptions in prompts.values():
                if not isinstance(descriptions, list) or not descriptions:
                    raise ValueError("Every prompt category needs descriptions")
                tokens = tokenizer([f"a photo of {description}." for description in descriptions]).to(device)
                feature = model.encode_text(tokens, normalize=True).mean(dim=0)
                category_features.append(feature / feature.norm())
            self.text_features = torch.stack(category_features)
            model.encode_image(torch.zeros(1, 3, 256, 256, device=device))
        self.image_encoder = model.visual
        del model
        self.references = load_references(settings["root"]) if settings["recognition"] != "text" else []
        if settings["recognition"] == "reference" and not self.references:
            raise ValueError("No reference photos. Add references first.")
        reference_features = []
        from PIL import Image, ImageOps

        for record in self.references:
            image_path = settings["root"] / "references" / record["file"]
            with Image.open(image_path) as source_image:
                image = ImageOps.exif_transpose(source_image).convert("RGB")
                reference_features.append(self.encode_image(image))
        self.reference_features = torch.cat(reference_features) if reference_features else None
        notify(f"MobileCLIP ready: {settings['recognition']}; {len(self.references)} references")

    def encode_image(self, image):
        from PIL import Image, ImageOps

        square_image = ImageOps.pad(
            image,
            (256, 256),
            method=Image.Resampling.BILINEAR,
            color=(127, 127, 127)
        )
        tensor = self.preprocess(square_image).unsqueeze(0).to(self.device)
        with self.torch.inference_mode():
            features = self.image_encoder(tensor)
            return self.torch.nn.functional.normalize(features, dim=-1)

    def crop(self, image, box):
        from PIL import Image

        image_height, image_width = image.shape[:2]
        x1, y1, x2, y2 = box
        horizontal_padding = (x2 - x1) * self.settings["crop_padding"]
        vertical_padding = (y2 - y1) * self.settings["crop_padding"]
        left = max(0, int(x1 - horizontal_padding))
        top = max(0, int(y1 - vertical_padding))
        right = min(image_width, int(x2 + horizontal_padding))
        bottom = min(image_height, int(y2 + vertical_padding))
        if right <= left or bottom <= top:
            raise ValueError("Detector returned an empty crop")
        rgb_crop = image[top:bottom, left:right, ::-1].copy()
        return Image.fromarray(rgb_crop)

    def predict(self, image, box):
        started_at = time.monotonic()
        image_features = self.encode_image(self.crop(image, box))
        with self.torch.inference_mode():
            text_scores = (image_features @ self.text_features.T)[0].cpu().tolist()
            reference_scores = []
            if self.reference_features is not None:
                reference_scores = (image_features @ self.reference_features.T)[0].cpu().tolist()
        text_result = text_decision(self.labels, text_scores, self.settings)
        reference_result = reference_decision(self.references, reference_scores, self.settings)
        result = select_recognition(text_result, reference_result, self.settings["recognition"])
        result["ms"] = (time.monotonic() - started_at) * 1000
        return result


