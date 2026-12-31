"""RGB frame sources for the local follow-me loop.

Production: rpicam-vid writes raw rgb888 frames to stdout, avoiding any
cross-interpreter camera bridge (picamera2 is Ubuntu apt / system Python,
while tflite-runtime 2.14.0 needs Python 3.11 + numpy<2).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image


class RpicamRawSource:
    """Yields fixed-size RGB888 frames from `rpicam-vid`."""

    def __init__(self, width: int = 320, height: int = 320, fps: int = 15, command: str = "rpicam-vid") -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self.command = command
        self.frame_bytes = width * height * 3
        self.proc: subprocess.Popen | None = None

    def open(self) -> None:
        self.proc = subprocess.Popen(
            [
                self.command,
                "--width", str(self.width),
                "--height", str(self.height),
                "--framerate", str(self.fps),
                "--codec", "raw",
                "--format", "rgb888",
                "--inline",
                "-o", "-",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def read(self) -> np.ndarray | None:
        assert self.proc is not None and self.proc.stdout is not None
        buf = self.proc.stdout.read(self.frame_bytes)
        if len(buf) != self.frame_bytes:
            return None
        return np.frombuffer(buf, dtype=np.uint8).reshape((self.height, self.width, 3)).copy()

    def close(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None


class ImageFileSource:
    """Repeats one still image for offline detector/controller testing."""

    def __init__(self, path: str | Path, width: int = 320, height: int = 320) -> None:
        self.path = Path(path)
        self.width = width
        self.height = height
        self.frame = np.asarray(
            Image.open(self.path).convert("RGB").resize((width, height)), dtype=np.uint8
        )

    def open(self) -> None:
        pass

    def read(self) -> np.ndarray:
        return self.frame.copy()

    def close(self) -> None:
        pass
