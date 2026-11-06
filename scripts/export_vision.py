#!/usr/bin/env python3
"""Train CNN on images/ and export weights + stable label order."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import torch
from PIL import Image
from torch.utils.data import DataLoader, Dataset

from src.config import MODELS_DIR, VISION_LABELS_PATH, VISION_WEIGHTS_PATH
from src.vision.model import CNN, transform


class ImagesFolder(Dataset):
    def __init__(self, root: Path):
        self.labels = sorted(p.name for p in root.iterdir() if p.is_dir())
        self.label_to_idx = {label: idx for idx, label in enumerate(self.labels)}
        self.samples: list[tuple[Path, int]] = []
        for label in self.labels:
            label_dir = root / label
            for path in sorted(label_dir.iterdir()):
                if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
                    self.samples.append((path, self.label_to_idx[label]))

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, index: int):
        path, label = self.samples[index]
        img = transform(Image.open(path).convert("RGB"))
        return torch.tensor(label, dtype=torch.long), img


def train_epoch(model, loader, optim, device, cost):
    model.train()
    total_loss = 0.0
    correct = 0
    total = 0
    for label, img in loader:
        label, img = label.to(device), img.to(device)
        logits = model(img)
        loss = cost(logits, label)
        optim.zero_grad()
        loss.backward()
        optim.step()
        total_loss += loss.item()
        correct += (torch.argmax(logits, dim=-1) == label).sum().item()
        total += label.size(0)
    return total_loss / max(len(loader), 1), correct / max(total, 1)


def main() -> None:
    images_dir = Path("images")
    if not images_dir.exists():
        raise SystemExit("images/ directory not found")

    dataset = ImagesFolder(images_dir)
    if len(dataset) == 0:
        raise SystemExit("No training images found")

    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    loader = DataLoader(dataset, batch_size=4, shuffle=True)
    model = CNN(n_class=len(dataset.labels)).to(device)
    optim = torch.optim.Adam(model.parameters(), lr=1e-3)
    cost = torch.nn.CrossEntropyLoss()

    for epoch in range(20):
        loss, acc = train_epoch(model, loader, optim, device, cost)
        print(f"Epoch {epoch} | loss={loss:.6f} | acc={acc:.4f}")

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), VISION_WEIGHTS_PATH)
    with open(VISION_LABELS_PATH, "w", encoding="utf-8") as f:
        json.dump({"labels": dataset.labels}, f, indent=2, ensure_ascii=False)

    print(f"Saved {VISION_WEIGHTS_PATH}")
    print(f"Saved {VISION_LABELS_PATH} ({dataset.labels})")


if __name__ == "__main__":
    main()
