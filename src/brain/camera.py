from __future__ import annotations

from pathlib import Path

from src.config import ALERT_COMPONENT, CAMERA_DIR
from src.vision.inference import VisionInference

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


class DirectoryCamera:
    """Latest image dropped in a folder on the Mac. The board never sends the frame."""

    def __init__(self, directory: Path | None = None, vision: VisionInference | None = None) -> None:
        self.directory = directory or CAMERA_DIR
        self.vision = vision or VisionInference()

    def latest_alert(self) -> dict | None:
        """Vision decision for the alarm relay.

        Danger → alert on. Any other classified label → alert off.
        Returns None only when there is no model or no frame (no decision).
        """
        if self.vision.model is None:
            return None
        frame = self._newest_frame()
        if frame is None:
            return None
        result = self.vision.predict_bytes(frame.read_bytes())
        on = result["action"] == "danger"
        return {
            "function": "alert",
            "kwargs": {"on": on, "reason": result["label"], "name": ALERT_COMPONENT},
        }

    def _newest_frame(self) -> Path | None:
        if not self.directory.exists():
            return None
        frames = [path for path in self.directory.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES]
        if not frames:
            return None
        return max(frames, key=lambda path: path.stat().st_mtime)
