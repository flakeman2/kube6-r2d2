"""Coral Edge TPU object detection using EfficientDet-Lite0 (int8, edgetpu)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import time

import numpy as np
from tflite_runtime.interpreter import Interpreter, load_delegate


@dataclass(frozen=True)
class Detection:
    label: str
    score: float
    # Normalized (x0, y0, x1, y1) in [0, 1]
    box: tuple[float, float, float, float]

    @property
    def center_x(self) -> float:
        return (self.box[0] + self.box[2]) / 2.0

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]


class PersonDetector:
    """Wraps tflite-runtime + libedgetpu for EfficientDet-Lite0 320x320."""

    def __init__(
        self,
        model_path: str | Path = "/home/pi/robot/models/efficientdet_lite0_320_ptq_edgetpu.tflite",
        labels_path: str | Path = "/home/pi/robot/models/coco_labels.txt",
        threshold: float = 0.45,
        device: str = "usb",
    ) -> None:
        self.model_path = Path(model_path)
        self.labels_path = Path(labels_path)
        self.threshold = threshold
        self.labels = self.labels_path.read_text().splitlines()
        self.delegate = load_delegate("libedgetpu.so.1", {"device": device})
        self.interpreter = Interpreter(
            model_path=str(self.model_path),
            experimental_delegates=[self.delegate],
        )
        self.interpreter.allocate_tensors()
        self.input_detail = self.interpreter.get_input_details()[0]
        self.output_details = self.interpreter.get_output_details()
        self.width = int(self.input_detail["shape"][1])
        self.height = int(self.input_detail["shape"][2])
        self.last_latency_ms = 0.0

    def detect(self, rgb: np.ndarray) -> list[Detection]:
        """Run inference on an RGB uint8 array; returns filtered detections."""
        if rgb.shape[:2] != (self.height, self.width):
            raise ValueError(f"expected {self.width}x{self.height} RGB, got {rgb.shape}")
        if rgb.dtype != np.uint8:
            rgb = rgb.astype(np.uint8)
        self.interpreter.set_tensor(self.input_detail["index"], rgb.reshape(self.input_detail["shape"]))

        t0 = time.perf_counter()
        self.interpreter.invoke()
        self.last_latency_ms = (time.perf_counter() - t0) * 1000.0

        # EfficientDet-Lite0 output order: boxes [N,4] (y0,x0,y1,x1),
        # classes [N], scores [N], valid count [1].
        boxes = self.interpreter.get_tensor(self.output_details[0]["index"])[0]
        classes = self.interpreter.get_tensor(self.output_details[1]["index"])[0].astype(int)
        scores = self.interpreter.get_tensor(self.output_details[2]["index"])[0]
        count = int(self.interpreter.get_tensor(self.output_details[3]["index"])[0])

        results: list[Detection] = []
        for i in range(min(count, len(scores))):
            score = float(scores[i])
            if score < self.threshold:
                continue
            y0, x0, y1, x1 = (float(v) for v in boxes[i])
            cls = classes[i]
            label = self.labels[cls] if 0 <= cls < len(self.labels) else str(cls)
            results.append(
                Detection(
                    label=label,
                    score=score,
                    box=(min(max(x0, 0.0), 1.0), min(max(y0, 0.0), 1.0),
                         min(max(x1, 0.0), 1.0), min(max(y1, 0.0), 1.0)),
                )
            )
        return results

    def best_person(self, rgb: np.ndarray) -> Detection | None:
        people = [d for d in self.detect(rgb) if d.label == "person"]
        return max(people, key=lambda d: d.score) if people else None
