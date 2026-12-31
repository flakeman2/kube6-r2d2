#!/usr/bin/env python3
"""Port of flakeman2/PyTalk-R2D2 r2d2.py to modern Python 3.

Plays the 29 R2-D2 phoneme WAVs (22050 Hz, 16-bit mono) for alphabetic
characters in the input string. Playback uses `aplay` (ALSA) by default, or
`sounddevice --backend sounddevice` when a PortAudio host is available; no
`pyaudio` build or hardcoded python3.5 shebang required.

Usage:
    ./r2d2_say.py "hello there"
    ./r2d2_say.py --wav /tmp/r2d2.wav "beep boop"
    ./r2d2_say.py --list-devices

Original phoneme sounds: MIT (c) 2015 SCHOCH Hugo, extracted from Leylosh's
Scratch project https://scratch.mit.edu/projects/766189/
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import wave
from pathlib import Path

SOUNDS_DIR = Path(__file__).resolve().parent / "sounds"
SAMPLE_RATE = 22050
SAMPLE_WIDTH = 2
CHANNELS = 1


def phoneme_bytes(word: str, sounds_dir: Path = SOUNDS_DIR) -> bytes:
    """Concatenate PCM frames for each alphabetic character in `word`."""
    data = bytearray()
    for letter in word.lower():
        if not letter.isalpha():
            continue
        wav_path = sounds_dir / f"{letter}.wav"
        if not wav_path.exists():
            raise FileNotFoundError(wav_path)
        with wave.open(str(wav_path), "rb") as f:
            if (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (CHANNELS, SAMPLE_WIDTH, SAMPLE_RATE):
                raise ValueError(f"unexpected WAV format in {wav_path}")
            data.extend(f.readframes(f.getnframes()))
    return bytes(data)


def write_wav(data: bytes, path: str | Path) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(data)


def play_aplay(data: bytes, device: str | int | None = None) -> None:
    """Play raw 16-bit mono PCM through ALSA `aplay`."""
    cmd = ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1"]
    if device is not None:
        cmd += ["-D", str(device)]
    proc = subprocess.run(cmd, input=data, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"aplay failed with exit code {proc.returncode}")


def play_sounddevice(data: bytes, device: str | int | None = None) -> None:
    import numpy as np
    import sounddevice as sd

    sd.play(np.frombuffer(data, dtype="<i2"), samplerate=SAMPLE_RATE, device=device)
    sd.wait()


def play_pcm(data: bytes, device: str | int | None = None, backend: str = "aplay") -> None:
    """Play raw 16-bit mono PCM via ALSA (default) or PortAudio."""
    if not data:
        return
    if backend == "sounddevice":
        try:
            play_sounddevice(data, device=device)
            return
        except Exception as exc:  # noqa: BLE001 - aplay is the fallback path
            print(f"sounddevice playback unavailable ({exc}), trying aplay", file=sys.stderr)
    play_aplay(data, device=device)


def say(
    word: str,
    output_wav: str | Path | None = None,
    device: str | int | None = None,
    backend: str = "aplay",
) -> bytes:
    data = phoneme_bytes(word)
    if output_wav:
        write_wav(data, output_wav)
    play_pcm(data, device=device, backend=backend)
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description="Speak text in R2-D2 phonemes")
    parser.add_argument("text", nargs="?", help="text to speak (alphabetic characters are played)")
    parser.add_argument("--wav", help="also save the rendered WAV to this path")
    parser.add_argument("--device", help="ALSA device for aplay (e.g. default, plughw:0,0)")
    parser.add_argument("--backend", choices=["aplay", "sounddevice"], default="aplay")
    parser.add_argument("--out-wav", action="store_true", help="write out.wav like the original r2d2.py")
    parser.add_argument("--list-devices", action="store_true", help="list ALSA playback devices via aplay -l")
    args = parser.parse_args()

    if args.list_devices:
        subprocess.run(["aplay", "-l"], check=True)
        return 0
    if args.text is None:
        parser.error("provide text to speak (or --list-devices)")

    out = args.wav or ("out.wav" if args.out_wav else None)
    say(args.text, output_wav=out, device=args.device, backend=args.backend)
    return 0


if __name__ == "__main__":
    sys.exit(main())
