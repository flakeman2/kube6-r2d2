"""Chassis abstraction and proportional follow-me controller with safety interlocks.

Motor duties follow the Freenove upstream convention (+duty = forward).
kube6's local clone of upstream Freenove_4WD_Smart_Car_Kit_for_Raspberry_Pi
carries a committed patch (`2ad3cc1`, `/home/pi/motor-direction.patch`) that
inverts Ordinary_Car.set_motor_model() for its chassis wiring, so positive
values here drive the robot forward.

Safety: the front HC-SR04 ultrasonic sensor is a hard interlock. If it reports
a distance below `stop_distance_cm`, all motors stop immediately, regardless
of what the TPU sees. If the sensor returns None (no echo), the robot also
stops rather than driving blind.
"""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from pathlib import Path

from .detector import Detection

REPO_ROOT = Path(__file__).resolve().parent.parent
FREENOVE_SERVER = Path("/home/pi/github.com/Freenove_4WD_Smart_Car_Kit_for_Raspberry_Pi/Code/Server")


@dataclass
class DriveCommand:
    left: int
    right: int
    reason: str


class FollowController:
    """Maps the best person bounding box to left/right PCA9685 motor duties."""

    def __init__(
        self,
        kp_steer: float = 1.15,
        cruise_duty: int = 1500,
        min_duty: int = 650,
        close_box_width: float = 0.55,
        stop_distance_cm: float = 28.0,
        lost_timeout_s: float = 1.5,
    ) -> None:
        self.kp_steer = kp_steer
        self.cruise_duty = cruise_duty
        self.min_duty = min_duty
        self.close_box_width = close_box_width
        self.stop_distance_cm = stop_distance_cm
        self.lost_timeout_s = lost_timeout_s
        self.last_seen = 0.0

    def update(self, person: Detection | None, front_distance_cm: float | None, now: float | None = None) -> DriveCommand:
        now = now if now is not None else time.monotonic()

        # Hard safety interlock first.
        if front_distance_cm is None or front_distance_cm <= self.stop_distance_cm:
            self.last_seen = 0.0
            return DriveCommand(0, 0, f"obstacle/echo: {front_distance_cm} cm")

        if person is None:
            if now - self.last_seen > self.lost_timeout_s:
                return DriveCommand(0, 0, "person lost")
            # Brief occlusion: coast slowly instead of aggressive spinning.
            return DriveCommand(0, 0, "person occluded (grace)")

        self.last_seen = now
        error = person.center_x - 0.5  # +: person on the right
        steer = max(-1.0, min(1.0, self.kp_steer * error))

        # Slow down as the person's box grows; a very large box means we are close.
        proximity = min(1.0, max(0.0, (self.close_box_width - person.width) / self.close_box_width))
        base = self.min_duty + int((self.cruise_duty - self.min_duty) * proximity)

        left = int(base * (1.0 + steer))
        right = int(base * (1.0 - steer))
        left = max(-self.cruise_duty, min(self.cruise_duty, left))
        right = max(-self.cruise_duty, min(self.cruise_duty, right))
        return DriveCommand(left, right, f"person score={person.score:.2f} x={person.center_x:.2f} w={person.width:.2f}")


class ChassisDriver:
    """Uses the real Freenove modules; `dry_run=True` prints instead of touching GPIO."""

    def __init__(self, dry_run: bool = False, freenove_path: Path = FREENOVE_SERVER) -> None:
        self.dry_run = dry_run
        self.motor = None
        self.sonic = None
        self.infrared = None
        if not dry_run:
            # Ubuntu 26.04's /dev/gpiomem is root:0600; gpiozero's native pin
            # factory fails. LGPIOFactory uses /dev/gpiochip0 (group dialout).
            from gpiozero import Device
            from gpiozero.pins.lgpio import LGPIOFactory

            Device.pin_factory = LGPIOFactory()

            # smbus2 provides the SMBus API used by Freenove's pca9685.py/adc.py.
            sys.path.insert(0, str(REPO_ROOT / "compat"))
            sys.path.insert(0, str(freenove_path))
            from motor import Ordinary_Car  # type: ignore
            from ultrasonic import Ultrasonic  # type: ignore
            from infrared import Infrared  # type: ignore

            self.motor = Ordinary_Car()
            self.sonic = Ultrasonic()
            self.infrared = Infrared()

    def front_distance_cm(self) -> float | None:
        if self.sonic is None:
            return 999.0
        return self.sonic.get_distance()

    def line_sensors(self) -> tuple[int, int, int] | None:
        if self.infrared is None:
            return None
        return tuple(self.infrared.read_one_infrared(ch) for ch in (1, 2, 3))  # type: ignore[return-value]

    def drive(self, cmd: DriveCommand) -> None:
        if self.motor is None:
            return
        # Freenove set_motor_model(left_upper, left_lower, right_upper, right_lower)
        self.motor.set_motor_model(cmd.left, cmd.left, cmd.right, cmd.right)

    def stop(self) -> None:
        self.drive(DriveCommand(0, 0, "stop"))
        if self.motor is not None:
            self.motor.close()
        if self.sonic is not None:
            self.sonic.close()
        if self.infrared is not None:
            self.infrared.close()
