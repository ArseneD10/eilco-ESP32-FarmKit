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
WINDOW_NAME = "Debug voleur"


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


def draw_overlay(frame_bgr, mean_prob: float | None, voleur: bool) -> None:
    """Annotate the frame in-place for on-screen debug."""
    h, w = frame_bgr.shape[:2]
    if mean_prob is None:
        status = "En attente du 1er batch…"
        color = (200, 200, 200)
    elif voleur:
        status = f"ALERTE VOLEUR  p={mean_prob:.3f}"
        color = (0, 0, 255)
        cv2.rectangle(frame_bgr, (0, 0), (w - 1, h - 1), color, 8)
        banner_h = 56
        cv2.rectangle(frame_bgr, (0, 0), (w, banner_h), (0, 0, 180), -1)
        cv2.putText(
            frame_bgr,
            status,
            (16, 38),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return
    else:
        status = f"OK  p(voleur)={mean_prob:.3f}"
        color = (0, 200, 0)

    cv2.putText(
        frame_bgr,
        status,
        (16, 36),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        color,
        2,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame_bgr,
        "q = quitter",
        (16, h - 16),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (220, 220, 220),
        1,
        cv2.LINE_AA,
    )


def main() -> None:
    device = pick_device()
    print(f"device={device} | weights={WEIGHTS_PATH}")
    model = load_model(device)

    cap = cv2.VideoCapture(CAMERA_INDEX)
    if not cap.isOpened():
        raise RuntimeError(f"Impossible d'ouvrir la webcam (index={CAMERA_INDEX})")

    print(f"Webcam OK — batch={BATCH_SIZE}, seuil={THRESHOLD}. Touche q pour quitter.")
    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_NORMAL)

    batch_tensors: list[torch.Tensor] = []
    mean_prob: float | None = None
    voleur = False

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                print("Frame webcam invalide, nouvel essai…")
                continue

            batch_tensors.append(frame_to_tensor(frame))
            if len(batch_tensors) >= BATCH_SIZE:
                mean_prob = predict_batch(model, batch_tensors, device)
                batch_tensors.clear()
                voleur = mean_prob > THRESHOLD
                print(f"batch mean p(voleur)={mean_prob:.3f}")
                if voleur:
                    alert_voleur(mean_prob)

            draw_overlay(frame, mean_prob, voleur)
            cv2.imshow(WINDOW_NAME, frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                print("Arrêt (q).")
                break
    except KeyboardInterrupt:
        print("\nArrêt.")
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
