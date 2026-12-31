"""Minimal `smbus` -> `smbus2` compatibility shim for Freenove's pca9685.py / adc.py.

The robot venv runs Python 3.11 (required by tflite-runtime 2.14.0), whereas
Ubuntu's python3-smbus is built for the system Python 3.14. smbus2 is pure
Python and exposes the same SMBus API.
"""

from smbus2 import SMBus  # noqa: F401

try:
    from smbus2 import SMBusWrapper  # noqa: F401
except ImportError:  # removed in smbus2 0.6; Freenove only uses SMBus
    from contextlib import contextmanager

    @contextmanager
    def SMBusWrapper(bus_num: int = 1):  # type: ignore[no-redef]
        with SMBus(bus_num) as bus:
            yield bus
