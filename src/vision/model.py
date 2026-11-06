from __future__ import annotations

import torch
import torch.nn as nn
import torchvision.transforms.v2 as T
from PIL import Image


class CNN(nn.Module):
    def __init__(self, n_class: int = 3, fc_size: int = 64):
        super().__init__()
        self.k1 = nn.Sequential(
            nn.Conv2d(3, out_channels=16, kernel_size=5, padding=1),
            nn.LeakyReLU(),
            nn.BatchNorm2d(16),
            nn.AvgPool2d(2, 2),
        )
        self.k2 = nn.Sequential(
            nn.Conv2d(16, out_channels=32, kernel_size=5, padding=1),
            nn.LeakyReLU(),
            nn.BatchNorm2d(32),
            nn.AvgPool2d(2, 2),
        )
        self.k3 = nn.Sequential(
            nn.Conv2d(32, out_channels=64, kernel_size=3, padding=1),
            nn.LeakyReLU(),
            nn.BatchNorm2d(64),
            nn.AvgPool2d(2, 2),
        )
        self.k4 = nn.Sequential(
            nn.Conv2d(64, out_channels=64, kernel_size=3, padding=1),
            nn.LeakyReLU(),
            nn.BatchNorm2d(64),
            nn.AvgPool2d(2, 2),
        )
        self.pool = nn.MaxPool2d(4, 4)
        self.fc1 = nn.Linear(2304, fc_size)
        self.fc2 = nn.Linear(fc_size, n_class)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = self.k1(x)
        x = self.k2(x)
        x = self.k3(x)
        x = self.pool(x)
        x = torch.flatten(x, 1, -1)
        x = torch.relu(self.fc1(x))
        return self.fc2(x)


def transform(img: Image.Image, sz: int = 224) -> torch.Tensor:
    tr = T.Compose(
        [
            T.Resize((sz, sz)),
            T.ToImage(),
            T.ToDtype(torch.float32, scale=True),
            T.Normalize(mean=[0.5, 0.5, 0.5], std=[0.5, 0.5, 0.5]),
        ]
    )
    return tr(img)
