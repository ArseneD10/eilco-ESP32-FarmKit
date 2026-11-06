from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

import torch
from PIL import Image

from src.config import VISION_ACTIONS, VISION_LABELS_PATH, VISION_WEIGHTS_PATH
from src.vision.model import CNN, transform


class VisionInference:
    def __init__(
        self,
        weights_path: Path | None = None,
        labels_path: Path | None = None,
        actions: dict[str, str] | None = None,
    ) -> None:
        self.weights_path = weights_path or VISION_WEIGHTS_PATH
        self.labels_path = labels_path or VISION_LABELS_PATH
        self.actions = actions or VISION_ACTIONS
        self.labels: list[str] = []
        self.model: CNN | None = None
        self.device = self._pick_device()

    @staticmethod
    def _pick_device() -> torch.device:
        if torch.backends.mps.is_available():
            return torch.device("mps")
        if torch.cuda.is_available():
            return torch.device("cuda")
        return torch.device("cpu")

    def load(self) -> None:
        if not self.labels_path.exists():
            raise FileNotFoundError(f"Missing labels file: {self.labels_path}")
        if not self.weights_path.exists():
            raise FileNotFoundError(f"Missing weights file: {self.weights_path}")

        with open(self.labels_path, encoding="utf-8") as f:
            payload = json.load(f)
        self.labels = list(payload["labels"])

        self.model = CNN(n_class=len(self.labels))
        state = torch.load(self.weights_path, map_location=self.device, weights_only=True)
        self.model.load_state_dict(state)
        self.model.to(self.device)
        self.model.eval()

    def predict_bytes(self, content: bytes) -> dict[str, str | int | float]:
        if self.model is None:
            raise RuntimeError("Vision model not loaded")

        img = Image.open(BytesIO(content)).convert("RGB")
        tensor = transform(img).unsqueeze(0).to(self.device)
        with torch.no_grad():
            logits = self.model(tensor)
            probs = torch.softmax(logits, dim=-1).squeeze(0)
            class_idx = int(torch.argmax(probs).item())
            confidence = float(probs[class_idx].item())

        label = self.labels[class_idx]
        action = self.actions.get(label, "ok")
        return {
            "label": label,
            "action": action,
            "class_index": class_idx,
            "confidence": round(confidence, 4),
        }
