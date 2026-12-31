"""Local follow-me main loop: CSI camera -> Coral TPU -> Freenove chassis -> R2-D2 voice."""

from __future__ import annotations

import argparse
import logging
import threading
import time

from .camera import ImageFileSource, RpicamRawSource
from .controller import ChassisDriver, FollowController
from .detector import PersonDetector

LOG = logging.getLogger("kube6-r2d2")


class VoiceAnnouncer:
    """Non-blocking R2-D2 chirps on acquire/lost events (debounced)."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.last_event_time = 0.0

    def event(self, text: str, cooldown_s: float = 8.0) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        if now - self.last_event_time < cooldown_s:
            return
        self.last_event_time = now
        threading.Thread(target=self._say, args=(text,), daemon=True).start()

    @staticmethod
    def _say(text: str) -> None:
        try:
            from r2d2_say import say

            say(text)
            LOG.info("R2D2 said: %s", text)
        except Exception:  # noqa: BLE001 - audio must never stop the motors
            LOG.exception("R2-D2 playback failed")


def run(args: argparse.Namespace) -> None:
    detector = PersonDetector(model_path=args.model, labels_path=args.labels, threshold=args.threshold)
    source = ImageFileSource(args.image, detector.width, detector.height) if args.image else RpicamRawSource(
        width=detector.width, height=detector.height, fps=args.fps, command=args.rpicam
    )
    chassis = ChassisDriver(dry_run=args.dry_run)
    controller = FollowController(
        kp_steer=args.kp_steer,
        cruise_duty=args.cruise_duty,
        stop_distance_cm=args.stop_distance_cm,
        lost_timeout_s=args.lost_timeout_s,
    )
    voice = VoiceAnnouncer(enabled=args.voice and not args.dry_run)
    LOG.info("detector %dx%d ready; dry_run=%s", detector.width, detector.height, args.dry_run)

    had_person = False
    source.open()
    try:
        while True:
            frame = source.read()
            if frame is None:
                LOG.warning("no frame from camera source")
                time.sleep(0.2)
                continue

            person = detector.best_person(frame)
            distance = chassis.front_distance_cm()
            cmd = controller.update(person, distance)

            if person is not None and not had_person:
                voice.event("beep")
            elif person is None and had_person:
                voice.event("boop")
            had_person = person is not None

            chassis.drive(cmd)
            if args.verbose:
                LOG.info(
                    "tpu=%.1fms sonic=%s cmd=(%d,%d) %s",
                    detector.last_latency_ms, distance, cmd.left, cmd.right, cmd.reason,
                )

            time.sleep(max(0.0, args.period - detector.last_latency_ms / 1000.0))
    except KeyboardInterrupt:
        LOG.info("stopping")
    finally:
        chassis.stop()
        source.close()


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="kube6 local follow-me robot")
    p.add_argument("--model", default="/home/pi/robot/models/efficientdet_lite0_320_ptq_edgetpu.tflite")
    p.add_argument("--labels", default="/home/pi/robot/models/coco_labels.txt")
    p.add_argument("--image", help="test against a still image instead of the CSI camera")
    p.add_argument("--rpicam", default="rpicam-vid", help="rpicam-vid binary (or libcamera-vid)")
    p.add_argument("--fps", type=int, default=15)
    p.add_argument("--period", type=float, default=0.12, help="target loop period in seconds")
    p.add_argument("--threshold", type=float, default=0.45)
    p.add_argument("--kp-steer", type=float, default=1.15)
    p.add_argument("--cruise-duty", type=int, default=1500)
    p.add_argument("--stop-distance-cm", type=float, default=28.0)
    p.add_argument("--lost-timeout-s", type=float, default=1.5)
    p.add_argument("--no-voice", dest="voice", action="store_false")
    p.add_argument("--dry-run", action="store_true", help="do not touch GPIO/I2C")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(parse_args())
