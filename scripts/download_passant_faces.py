#!/usr/bin/env python3
"""Download ~100 public faces (LFW mirror) into images/passant/."""

from __future__ import annotations

import argparse
import random
import shutil
import sys
import zipfile
from pathlib import Path
from urllib.request import urlretrieve

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Public LFW-A subset mirror (~15 MB). Full LFW auto-download is no longer
# offered by torchvision; this letter-A slice still has >1000 face crops.
LFW_URL = "https://data.brainchip.com/dataset-mirror/lfw/lfw-a.zip"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def _progress(block_num: int, block_size: int, total_size: int) -> None:
    if total_size <= 0:
        return
    done = min(block_num * block_size, total_size)
    pct = 100.0 * done / total_size
    mb = done / 1e6
    print(f"\r  downloading… {mb:.1f} MB ({pct:.0f}%)", end="", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100, help="Number of faces to keep")
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "images" / "passant",
        help="Output directory",
    )
    parser.add_argument(
        "--cache",
        type=Path,
        default=ROOT / "data" / "lfw",
        help="Download / extract cache directory",
    )
    parser.add_argument("--seed", type=int, default=42, help="Sampling seed")
    parser.add_argument(
        "--url",
        default=LFW_URL,
        help="LFW zip URL (default: brainchip lfw-a mirror)",
    )
    args = parser.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    args.cache.mkdir(parents=True, exist_ok=True)

    zip_path = args.cache / "lfw-a.zip"
    extract_dir = args.cache / "extracted"

    if not zip_path.exists():
        print(f"Downloading LFW from {args.url}")
        urlretrieve(args.url, zip_path, reporthook=_progress)
        print()
    else:
        print(f"Using cached archive {zip_path}")

    if not extract_dir.exists() or not any(extract_dir.rglob("*")):
        print(f"Extracting into {extract_dir}…")
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(extract_dir)

    candidates = sorted(
        p
        for p in extract_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES
    )
    if len(candidates) < args.count:
        raise SystemExit(
            f"Only found {len(candidates)} faces in archive, need {args.count}"
        )

    rng = random.Random(args.seed)
    sample = rng.sample(candidates, args.count)

    # Clear previous passant_*.jpg so re-runs stay deterministic.
    for old in args.out.glob("passant_*"):
        old.unlink()

    for i, src in enumerate(sorted(sample, key=lambda p: p.name), start=1):
        dst = args.out / f"passant_{i:03d}{src.suffix.lower()}"
        shutil.copy2(src, dst)
        if i % 20 == 0 or i == args.count:
            print(f"  {i}/{args.count} saved")

    print(f"Done: {args.count} faces in {args.out}")
    print(f"Cache kept at {args.cache} (gitignored). Delete with: rm -rf data/lfw")


if __name__ == "__main__":
    main()
