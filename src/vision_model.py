from torch import nn 
import torch 
import torchvision.transforms.v2 as T
from torch.utils.data import DataLoader, Dataset

import os
from PIL import Image

class Attention(nn.Module):

    def __init__(self, dim):
        super().__init__()
        self.attn=nn.MultiheadAttention(embed_dim=dim, num_heads=8, batch_first=True)
        self.norm1 = nn.LayerNorm(dim)
        self.norm2 = nn.LayerNorm(dim)
        self.ffn = nn.Sequential(
            nn.Linear(dim, dim),
            nn.ReLU(),
            nn.Linear(dim, dim)
        )

    def forward(self, x):
        w, _ = self.attn(x, x, x)
        x = x + w 
        x = self.norm1(x)
        return self.norm2(self.ffn(x))


class VisionModel(nn.Module):

    def __init__(self, img_size: int = 224, embedding_dim=512, div_grid = 8, depth: int = 3, n_classes: int = 3):
        super().__init__()
        self.grid = img_size // div_grid
        self.k_feature = nn.Sequential(nn.Conv2d(in_channels=3, out_channels=32, kernel_size=3, padding=1),
                                       nn.LeakyReLU(0.1),
                                       nn.Conv2d(in_channels=32, out_channels=64, kernel_size=5, padding=1), 
                                       nn.LeakyReLU(0.1),
                                       nn.Conv2d(in_channels=64, out_channels=embedding_dim, kernel_size=self.grid, stride=self.grid),
                                       nn.Flatten(-2, -1)
                                       )

        self.cls_token = nn.Parameter(torch.randn(embedding_dim, 1))
        self.transformer = nn.ModuleList(Attention(embedding_dim) for _ in range(depth))

        self.class_predictor = nn.Linear(embedding_dim, n_classes)
        
    def forward(self, x):
        tokens = self.k_feature(x)
        cls = self.cls_token.broadcast_to(x.size(0), *list(self.cls_token.shape))
        tokens = torch.concat([tokens, cls], dim=-1).transpose(-2, -1).contiguous()
        for t in self.transformer:
            tokens = t(tokens)
        cls = tokens[:, -1, :]
        return self.class_predictor(cls)
    

def transform(img, sz = 224) -> torch.Tensor:
    tr = T.Compose([
        T.Resize((sz, sz)),
        T.ToImage(),
        T.ToDtype(torch.float32, scale=True),
        T.Normalize(mean=[0.5, 0.5, 0.5], std=[0.5, 0.5, 0.5]),
    ])

    return tr(img)


class CNN(nn.Module):

    def __init__(self):
        super().__init__()

        self.k1 = nn.Sequential(nn.Conv2d(3, out_channels=16, kernel_size=5), nn.LeakyReLU(), nn.BatchNorm2d())

class ImagesFolder(Dataset):

    def __init__(self, dir: str = "images"):
        super().__init__()
        self.labels = os.listdir(dir)
        self.images_path = []
        self.images_label = []
        for idx, label in enumerate(self.labels):
            img = os.listdir(os.path.join(dir, label))
            img = [os.path.join(dir, label, im) for im in img]
            self.images_path.extend(img)
            self.images_label.extend([idx]*len(img))
        self.n_images = len(self.images_path)
        for label, path in zip(self.images_label, self.images_path):
            print(f"Label {label} | Path: {path}")
    
    def __len__(self):
        return self.n_images
    
    def __getitem__(self, index):
        path = self.images_path[index]
        label = self.images_label[index]
        img = transform(Image.open(path).convert("RGB"))
        return torch.Tensor([label]).to(torch.long), img



def train(model, optim, loader, device = "mps"):
    model.train()
    model.to(device)
    total_loss = torch.Tensor([0.0]).to(device)
    N = 0
    acc = 0.0
    cost = nn.CrossEntropyLoss()
 
    for label, img in loader:
        with torch.autograd.set_detect_anomaly(True, check_nan=False):
            label, img = label.to(device).squeeze(-1), img.to(device)
            y_hat = model(img)
            loss = cost(y_hat, label)
            acc += (torch.argmax(y_hat, dim=-1) == label).sum().item()

            optim.zero_grad()
            loss.backward()
            optim.step()

            total_loss += loss
            N += label.size(0)

    return total_loss.item() / len(loader), acc / N