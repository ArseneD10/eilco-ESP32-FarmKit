#!/usr/bin/env python3
"""Webcam loop: CNN binaire (passant=0, voleur=1), alerte si mean(batch) > 0.5."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import cv2
import torch
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.vision.model import CNN, transform

WEIGHTS_PATH = ROOT / "models" / "voleur_cnn.pt"
BATCH_SIZE = 4
THRESHOLD = 0.5
CAMERA_INDEX = 0
SOUND_PATH = "/System/Library/Sounds/Sosumi.aiff"


def pick_device() -> torch.device:
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def load_model(device: torch.device) -> CNN:
    if not WEIGHTS_PATH.exists():
        raise FileNotFoundError(
            f"Poids introuvables: {WEIGHTS_PATH}\n"
            "Entraîne d'abord vision_train.ipynb (cellule torch.save)."
        )
    model = CNN(n_class=1)
    state = torch.load(WEIGHTS_PATH, map_location=device, weights_only=True)
    model.load_state_dict(state)
    model.to(device)
    model.eval()
    return model


def alert_voleur(mean_prob: float) -> None:
    msg = f"VOLEUR DETECTE (mean={mean_prob:.3f})"
    try:
        result = subprocess.run(
            ["afplay", SOUND_PATH],
            check=False,
            capture_output=True,
            timeout=5,
        )
        if result.returncode != 0:
            print(msg)
        else:
            print(msg)
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        print(msg)


def frame_to_tensor(frame_bgr) -> torch.Tensor:
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    return transform(Image.fromarray(rgb))


@torch.no_grad()
def predict_batch(model: CNN, tensors: list[torch.Tensor], device: torch.device) -> float:
    batch = torch.stack(tensors).to(device)
    logits = model(batch).squeeze(-1)
    probs = torch.sigmoid(logits)
    return float(probs.mean().item())


def main() -> None:
    device = pick_device()
    print(f"device={device} | weights={WEIGHTS_PATH}")
    model = load_model(device)

    cap = cv2.VideoCapture(CAMERA_INDEX)
    if not cap.isOpened():
        raise RuntimeError(f"Impossible d'ouvrir la webcam (index={CAMERA_INDEX})")

    print(f"Webcam OK — batch={BATCH_SIZE}, seuil={THRESHOLD}. Ctrl+C pour quitter.")
    try:
        while True:
            frames: list[torch.Tensor] = []
            while len(frames) < BATCH_SIZE:
                ok, frame = cap.read()
                if not ok:
                    print("Frame webcam invalide, nouvel essai…")
                    continue
                frames.append(frame_to_tensor(frame))

            mean_prob = predict_batch(model, frames, device)
            print(f"batch mean p(voleur)={mean_prob:.3f}")
            if mean_prob > THRESHOLD:
                alert_voleur(mean_prob)
    except KeyboardInterrupt:
        print("\nArrêt.")
    finally:
        cap.release()


if __name__ == "__main__":
    main()
