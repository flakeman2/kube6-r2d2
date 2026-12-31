"""RGB frame sources for the local follow-me loop.

Production: Ubuntu's rpicam-apps 1.11.1 `rpicam-vid --codec yuv420` writes raw
I420 (YUV420P) frames to stdout; we convert to RGB888 with numpy in the venv.
This avoids any cross-interpreter camera bridge (picamera2 is Ubuntu apt /
system Python, while tflite-runtime 2.14.0 needs Python 3.11 + numpy<2).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image


def i420_to_rgb(buf: bytes, width: int, height: int) -> np.ndarray:
    """Decode one I420 (YUV420P, BT.601 limited-range) frame to RGB888."""
    y_len = width * height
    uv_len = y_len // 4
    if len(buf) != y_len + 2 * uv_len:
        raise ValueError(f"expected {y_len + 2 * uv_len} I420 bytes, got {len(buf)}")
    y = np.frombuffer(buf, dtype=np.uint8, count=y_len, offset=0).astype(np.float32).reshape(height, width)
    u = np.frombuffer(buf, dtype=np.uint8, count=uv_len, offset=y_len).astype(np.float32).reshape(height // 2, width // 2)
    v = np.frombuffer(buf, dtype=np.uint8, count=uv_len, offset=y_len + uv_len).astype(np.float32).reshape(height // 2, width // 2)
    u = np.repeat(np.repeat(u, 2, axis=0), 2, axis=1)
    v = np.repeat(np.repeat(v, 2, axis=0), 2, axis=1)
    c = y - 16.0
    r = np.clip(1.164 * c + 1.596 * (v - 128.0), 0, 255)
    g = np.clip(1.164 * c - 0.392 * (u - 128.0) - 0.813 * (v - 128.0), 0, 255)
    b = np.clip(1.164 * c + 2.017 * (u - 128.0), 0, 255)
    return np.stack((r, g, b), axis=-1).astype(np.uint8)


class RpicamRawSource:
    """Yields fixed-size RGB888 frames from `rpicam-vid --codec yuv420`."""

    def __init__(self, width: int = 320, height: int = 320, fps: int = 15, command: str = "rpicam-vid") -> None:
        self.width = width
        self.height = height
        self.fps = fps
        self.command = command
        self.frame_bytes = width * height * 3 // 2
        self.proc: subprocess.Popen | None = None

    def open(self) -> None:
        self.proc = subprocess.Popen(
            [
                self.command,
                "--nopreview",
                "--width", str(self.width),
                "--height", str(self.height),
                "--framerate", str(self.fps),
                "--codec", "yuv420",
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
        return i420_to_rgb(buf, self.width, self.height)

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
