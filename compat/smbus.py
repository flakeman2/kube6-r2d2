"""Minimal `smbus` -> `smbus2` compatibility shim for Freenove's pca9685.py / adc.py.

The robot venv runs Python 3.11 (required by tflite-runtime 2.14.0), whereas
Ubuntu's python3-smbus is built for the system Python 3.14. smbus2 is pure
Python and exposes the same SMBus API.
"""

from smbus2 import SMBus, SMBusWrapper  # noqa: F401
