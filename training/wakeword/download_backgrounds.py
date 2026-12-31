#!/usr/bin/env python3
"""Download augmentation data for openWakeWord training (best-effort, resumable).

Streams from HuggingFace and writes 16 kHz 16-bit mono WAVs:

- mit_rirs/                 room impulse responses (davidscripka/MIT_environmental_impulse_responses)
- background_clips_audioset/ everyday sounds/speech (agkphysics/AudioSet, parquet shards)
- background_clips_fma/     music (rudraml/fma, 30 s clips)

Each source is skipped when its .done marker exists, so reruns continue where
they left off. A failing source is logged and does not abort the others; the
17 GB precomputed ACAV100M negative features (the main false-positive brake)
are downloaded by train_hey_r2d2.sh, not here.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import scipy.io.wavfile as wavfile
from datasets import Audio, load_dataset

SAMPLE_RATE = 16000


def write_wav(path: Path, array: np.ndarray) -> None:
    if array.dtype.kind == "f":
        array = (np.clip(array, -1.0, 1.0) * 32767).astype(np.int16)
    wavfile.write(str(path), SAMPLE_RATE, array.astype(np.int16))


def done(d: Path) -> bool:
    return (d / ".done").exists()


def mark_done(d: Path) -> None:
    (d / ".done").touch()


def mit_rirs(root: Path, n_max: int = 400) -> None:
    d = root / "mit_rirs"
    if done(d):
        print("mit_rirs: done", flush=True)
        return
    d.mkdir(parents=True, exist_ok=True)
    try:
        ds = load_dataset("davidscripka/MIT_environmental_impulse_responses", split="train", streaming=True)
        n = 0
        for i, row in enumerate(ds):
            if i >= n_max:
                break
            out = d / row["audio"]["path"].split("/")[-1]
            if out.exists():
                continue
            write_wav(out, row["audio"]["array"])
            n += 1
        mark_done(d)
        print(f"mit_rirs: wrote {n} files", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"mit_rirs: FAILED ({e}) — training will skip reverb augmentation", flush=True)


def audioset(root: Path, n_max: int = 1500) -> None:
    d = root / "background_clips_audioset"
    if done(d):
        print("audioset: done", flush=True)
        return
    d.mkdir(parents=True, exist_ok=True)
    try:
        ds = load_dataset("agkphysics/AudioSet", split="train", streaming=True)
        n = 0
        for row in ds:
            if n >= n_max:
                break
            audio = row.get("audio")
            if audio is None or audio.get("array") is None or len(audio["array"]) == 0:
                continue
            name = audio["path"].split("/")[-1].rsplit(".", 1)[0] + ".wav"
            write_wav(d / name, audio["array"])
            n += 1
        mark_done(d)
        print(f"audioset: wrote {n} files", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"audioset: FAILED ({e}) — background augmentation will be music-only", flush=True)


def fma(root: Path, n_max: int = 240) -> None:
    d = root / "background_clips_fma"
    if done(d):
        print("fma: done", flush=True)
        return
    d.mkdir(parents=True, exist_ok=True)
    try:
        ds = load_dataset("rudraml/fma", name="small", split="train", streaming=True)
        ds = ds.cast_column("audio", Audio(sampling_rate=SAMPLE_RATE))
        n = 0
        for row in ds:
            if n >= n_max:
                break
            audio = row.get("audio")
            if audio is None or audio.get("array") is None or len(audio["array"]) == 0:
                continue
            write_wav(d / audio["path"].split("/")[-1].replace(".mp3", ".wav"), audio["array"])
            n += 1
        mark_done(d)
        print(f"fma: wrote {n} files ({n * 30 // 60} min of music)", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"fma: FAILED ({e}) — background augmentation will be sounds-only", flush=True)


if __name__ == "__main__":
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    root.mkdir(parents=True, exist_ok=True)
    mit_rirs(root)
    audioset(root)
    fma(root)
    print("backgrounds complete", flush=True)
