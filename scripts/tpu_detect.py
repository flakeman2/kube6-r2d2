#!/usr/bin/env python3
"""Run the Coral Edge TPU person detector on a still image (quick verification)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kube6_r2d2.detector import PersonDetector  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--image", default="/home/pi/robot/models/parrot.jpg")
    p.add_argument("--model", default="/home/pi/robot/models/efficientdet_lite0_320_ptq_edgetpu.tflite")
    p.add_argument("--labels", default="/home/pi/robot/models/coco_labels.txt")
    p.add_argument("--threshold", type=float, default=0.2)
    args = p.parse_args()

    detector = PersonDetector(args.model, args.labels, threshold=args.threshold)
    rgb = np.asarray(Image.open(args.image).convert("RGB").resize((detector.width, detector.height)), dtype=np.uint8)
    detections = detector.detect(rgb)
    print(f"{args.image}: {detector.last_latency_ms:.1f} ms, {len(detections)} detections above {args.threshold}")
    for d in detections:
        print(f"  {d.label:12s} {d.score:.2f} box={tuple(round(v, 3) for v in d.box)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
