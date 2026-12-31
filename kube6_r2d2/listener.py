"""Always-on speech listener for the kube6 robot: wake word -> STT -> intent.

Pipeline (all local, on the robot):

  arecord (USB mic, 16 kHz mono) -> openWakeWord "hey jarvis" -> capture the
  utterance with an energy/silence gate -> faster-whisper (base.en, int8,
  vad_filter) -> local intent table -> R2-D2 phoneme reply via r2d2_say.

This module is speech-only: it NEVER drives the motors. Matched intents are
logged (and later forwarded to the follow controller / LAN-only MCP server
once the chassis bench test passes and those pieces exist).

Usage:
  python -m kube6_r2d2.listener -v                          # live mic
  python -m kube6_r2d2.listener --once -v                   # exit after one exchange
  python -m kube6_r2d2.listener --wav /tmp/mic_speech.wav --once -v   # offline test
  python -m kube6_r2d2.listener --wake-model /path/m.onnx   # custom model later
"""

from __future__ import annotations

import argparse
import logging
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:  # for r2d2_say
    sys.path.insert(0, str(REPO_ROOT))

# Models are cached on the robot; never contact Hugging Face at load time.
# Keeps the listener working with the WAN down and right after boot, before
# NTP fixes the (RTC-less) clock — a stale clock breaks TLS outright.
os.environ.setdefault("HF_HUB_OFFLINE", "1")

SAMPLE_RATE = 16000
FRAME_SAMPLES = 1280  # 80 ms — the openWakeWord frame size
FRAME_BYTES = FRAME_SAMPLES * 2

log = logging.getLogger("listener")


# --------------------------------------------------------------------------- #
# Audio sources
# --------------------------------------------------------------------------- #
class MicStream:
    """Raw 16 kHz mono S16 frames from ALSA `arecord`.

    A daemon reader thread drains arecord into a queue so frames are never
    dropped while the main thread is busy transcribing or playing a reply.
    arecord's stderr is inherited so device errors show up in the log (the
    mic's ALSA card number shifts between boots, which otherwise surfaces as
    a confusing instant stream-EOF).
    """

    _EOF = object()

    def __init__(self, device: str) -> None:
        self.proc = subprocess.Popen(
            ["arecord", "-D", device, "-f", "S16_LE", "-r", str(SAMPLE_RATE),
             "-c", "1", "-t", "raw", "-q"],
            stdout=subprocess.PIPE,
        )
        self.queue: queue.Queue = queue.Queue()
        self._reader = threading.Thread(target=self._drain, daemon=True)
        self._reader.start()

    def _drain(self) -> None:
        while True:
            data = self.proc.stdout.read(FRAME_BYTES)
            if not data or len(data) < FRAME_BYTES:
                self.queue.put(self._EOF)
                return
            self.queue.put(np.frombuffer(data, dtype=np.int16))

    def frames(self):
        while True:
            item = self.queue.get()
            if item is self._EOF:
                raise RuntimeError(
                    f"arecord stream ended unexpectedly (exit={self.proc.poll()});"
                    f" check the capture device with `arecord -l`"
                )
            yield item

    def flush(self) -> None:
        """Drop everything buffered so listening starts from live audio.

        Called after a reply finishes playing: the backlog contains the
        robot's own chirps (and anything spoken while it was busy), which
        must not re-trigger the wake word.
        """
        dropped = 0
        while True:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                break
            if item is self._EOF:
                self.queue.put(self._EOF)
                break
            dropped += 1
        if dropped:
            log.debug("flushed %d stale frames (%.1fs)", dropped, dropped * 0.08)

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def first_capture_device() -> str | None:
    """First hardware capture card from `arecord -l`, as a plughw spec.

    Resolved at startup, not hardcoded: the USB mic's card number depends on
    enumeration order and changes across reboots.
    """
    out = subprocess.run(["arecord", "-l"], capture_output=True, text=True).stdout
    m = re.search(r"card (\d+):", out)
    return f"plughw:{m.group(1)},0" if m else None


def probe_capture_device(device: str, timeout_s: float = 3.0) -> bool:
    """True if `arecord -D device` starts producing frames."""
    try:
        p = subprocess.Popen(
            ["arecord", "-D", device, "-f", "S16_LE", "-r", str(SAMPLE_RATE),
             "-c", "1", "-t", "raw", "-q"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False
    try:
        import selectors

        sel = selectors.DefaultSelector()
        sel.register(p.stdout, selectors.EVENT_READ)
        ready = sel.select(timeout_s)
        sel.close()
        return bool(ready)
    finally:
        p.terminate()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()


def resolve_capture_device(requested: str) -> str:
    """Pick the capture device: an explicit spec if it works, else the first
    capture card found by `arecord -l`."""
    if requested != "auto" and probe_capture_device(requested):
        return requested
    detected = first_capture_device()
    if not detected:
        raise RuntimeError("no ALSA capture device found (`arecord -l` is empty)")
    if requested != "auto":
        log.warning("device %s failed; falling back to %s", requested, detected)
    if not probe_capture_device(detected):
        raise RuntimeError(f"capture device {detected} would not start")
    return detected


class WavSource:
    """Offline frames from a 16 kHz mono WAV (for --wav testing)."""

    def __init__(self, path: str) -> None:
        with wave.open(path, "rb") as wf:
            if wf.getframerate() != SAMPLE_RATE or wf.getnchannels() != 1:
                raise ValueError(f"{path} must be 16 kHz mono")
            self.data = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)

    def frames(self):
        for i in range(0, len(self.data), FRAME_SAMPLES):
            yield self.data[i:i + FRAME_SAMPLES]

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


# --------------------------------------------------------------------------- #
# Wake word
# --------------------------------------------------------------------------- #
class WakeEngine:
    """openWakeWord wrapper. `model` is a bundled name ('hey_jarvis') or a
    path to a custom .onnx (e.g. a future trained 'hey R2-D2')."""

    def __init__(self, model: str, vad_threshold: float = 0.0) -> None:
        from openwakeword.model import Model

        self.model_name = model
        self.oww = Model(wakeword_models=[model], inference_framework="onnx",
                         vad_threshold=vad_threshold)
        scores = self.oww.predict(np.zeros(FRAME_SAMPLES, dtype=np.int16))
        self.key = next(iter(scores), model)
        self.oww.reset()

    def score(self, chunk: np.ndarray) -> float:
        preds = self.oww.predict(chunk)
        return float(max(preds.values()))

    def reset(self) -> None:
        self.oww.reset()


# --------------------------------------------------------------------------- #
# Utterance capture (continues the same frame generator after the wake hit)
# --------------------------------------------------------------------------- #
def capture_utterance(frames, max_s: float, min_s: float, silence_s: float,
                      silence_db: float) -> np.ndarray | None:
    buf: list[np.ndarray] = []
    silent_for = 0.0
    got_speech = False
    deadline = time.monotonic() + max_s
    for chunk in frames:
        buf.append(chunk)
        x = chunk.astype(np.float32) / 32768.0
        rms_db = 20.0 * np.log10(np.sqrt((x ** 2).mean()) + 1e-12)
        if rms_db > silence_db:
            got_speech = True
            silent_for = 0.0
        else:
            silent_for += FRAME_SAMPLES / SAMPLE_RATE
        if got_speech and silent_for >= silence_s:
            break
        if time.monotonic() >= deadline:
            break
    audio = np.concatenate(buf)
    if not got_speech or len(audio) < min_s * SAMPLE_RATE:
        return None
    return audio


def write_wav(audio: np.ndarray, path: str) -> None:
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())


# --------------------------------------------------------------------------- #
# STT
# --------------------------------------------------------------------------- #
class Transcriber:
    def __init__(self, model: str = "base.en") -> None:
        from faster_whisper import WhisperModel

        self.engine = WhisperModel(model, device="cpu", compute_type="int8")

    def transcribe(self, audio: np.ndarray) -> str:
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            write_wav(audio, path)
            segments, _ = self.engine.transcribe(path, language="en",
                                                 beam_size=1, vad_filter=True)
            return " ".join(s.text.strip() for s in segments).strip()
        finally:
            os.unlink(path)


# --------------------------------------------------------------------------- #
# Intents (local, no network). Order matters: first match wins.
# --------------------------------------------------------------------------- #
INTENTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("stop",         (r"\bstop\b", r"\bhalt\b", r"\bstay\b", r"\bwait\b", r"\bwhoa\b")),
    ("follow",       (r"\bfollow\b", r"\bcome here\b", r"\bcome with me\b", r"\bthis way\b", r"\blet'?s go\b")),
    ("status",       (r"\bstatus\b", r"\bwhat do you see\b", r"\bwhere are you\b", r"\bbattery\b", r"\bhow are you\b")),
    ("voice_jarvis", (r"\bswitch to jarvis\b", r"\bjarvis mode\b", r"\bspeak english\b")),
    ("voice_r2d2",   (r"\bswitch to (?:r ?2 ?d ?2|artoo)\b", r"\br ?2 ?d ?2 mode\b")),
    ("hello",        (r"\bhello\b", r"\bhi\b", r"\bhey\b")),
)


def match_intent(text: str) -> str | None:
    low = text.lower()
    for name, patterns in INTENTS:
        if any(re.search(p, low) for p in patterns):
            return name
    return None


def reply(intent: str | None, text: str) -> None:
    """Speak an R2-D2 acknowledgment through r2d2_say (aplay, ALSA card 0)."""
    try:
        from r2d2_say import say
        if intent == "hello":
            say("hi")
        elif intent:
            say("ok")
        else:
            log.info("unmatched utterance: %r", text)
    except Exception as e:  # noqa: BLE001 — playback must never kill the loop
        log.warning("r2d2 reply failed: %s", e)


# --------------------------------------------------------------------------- #
# Main loop
# --------------------------------------------------------------------------- #
def run(args: argparse.Namespace) -> int:
    # Resolve the mic first so device problems fail fast, before model load.
    if args.wav:
        source: MicStream | WavSource = WavSource(args.wav)
    else:
        device = resolve_capture_device(args.device)
        log.info("capture device: %s", device)
        source = MicStream(device)
    wake = WakeEngine(args.wake_model, vad_threshold=args.vad_threshold)
    stt = Transcriber(args.stt_model)
    log.info("wake engine ready (model=%s, threshold=%.2f)", args.wake_model, args.threshold)
    log.info("stt ready (model=%s, int8, vad_filter)", args.stt_model)
    exchanges = 0
    try:
        frames = source.frames()
        while True:
            for chunk in frames:
                score = wake.score(chunk)
                if score < args.threshold:
                    continue

                log.info("WAKE %s score=%.3f — capturing utterance", wake.key, score)
                audio = capture_utterance(frames, args.max_utterance_s,
                                          args.min_utterance_s, args.silence_s,
                                          args.silence_db)
                if audio is None:
                    log.info("no speech after wake word")
                    continue

                if args.keep_wav:
                    write_wav(audio, args.keep_wav)
                    log.info("utterance saved to %s (%.1fs)", args.keep_wav,
                             len(audio) / SAMPLE_RATE)

                text = stt.transcribe(audio)
                log.info("heard: %r", text)
                if not text:
                    continue

                intent = match_intent(text)
                log.info("intent: %s", intent or "none")
                reply(intent, text)
                # Drop the backlog (robot's own chirps + anything spoken while
                # we were busy) and reset the wake model before scanning again.
                wake.reset()
                source.flush()

                exchanges += 1
                if args.once:
                    return 0
                break  # back to wake scanning on the same frame stream
            else:
                # WAV source exhausted without a wake hit
                if args.wav:
                    log.info("end of %s without a wake hit", args.wav)
                    return 1
    except KeyboardInterrupt:
        log.info("interrupted")
    finally:
        source.close()
    return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="kube6 speech listener (wake -> STT -> intent)")
    p.add_argument("--wake-model", default="hey_jarvis",
                   help="bundled openWakeWord name (hey_jarvis) or path to a custom .onnx")
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--vad-threshold", type=float, default=0.0,
                   help="optional silero-VAD gate (e.g. 0.5) to cut false positives")
    p.add_argument("--device", default="auto",
                   help="ALSA capture device; 'auto' picks the first card in `arecord -l` (card numbers shift across boots)")
    p.add_argument("--stt-model", default="base.en")
    p.add_argument("--silence-s", type=float, default=1.2, help="silence that ends an utterance")
    p.add_argument("--silence-db", type=float, default=-40.0, help="RMS level counted as silence")
    p.add_argument("--min-utterance-s", type=float, default=0.4)
    p.add_argument("--max-utterance-s", type=float, default=8.0)
    p.add_argument("--keep-wav", help="save the captured utterance to this WAV path")
    p.add_argument("--wav", help="offline test: process this 16 kHz mono WAV instead of the mic")
    p.add_argument("--once", action="store_true", help="exit after one wake exchange")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
