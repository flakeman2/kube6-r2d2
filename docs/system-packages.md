# System packages installed on kube6 (verified)

Audited on kube6 with `apt-mark showmanual` and `dpkg -l` after Phase 0–1
setup. Ubuntu 26.04.1 (`resolute`) arm64, kernel `7.0.0-1017-raspi`,
system Python 3.14.4.

## 1. apt packages added for the robot / Coral

### Camera, GPIO, and Freenove chassis (system Python 3.14)

| Package | Installed version | Role |
|---|---|---|
| `python3-pyqt5` | `5.15.11+dfsg-3build3` | Freenove `Code/Server/main.py -n` headless mode still creates a `QApplication` |
| `python3-picamera2` | `0.3.23-0ubuntu2` | Freenove `camera.py`, OV5647 CSI camera |
| `python3-libcamera` | `0.7.0-1ubuntu2` | libcamera Python bindings for picamera2 |
| `rpicam-apps` | `1.11.1-1ubuntu2` | `rpicam-vid --codec yuv420` raw I420 frame pipe into the Python 3.11 venv |
| `v4l-utils` | `1.32.0-2ubuntu1` | `v4l2-ctl`, `media-ctl` device/camera checks (`/dev/video0` unicam-image) |
| `device-tree-compiler` | `1.7.2-2ubuntu1` | `dtc` used to inspect `.dtbo` overlays while diagnosing the camera/ISP chain |
| `python3-gpiozero` | `2.0.1-0ubuntu2` | Freenove `ultrasonic.py` (HC-SR04), `infrared.py` (IR line sensors) |
| `python3-lgpio`, `python3-rpi-lgpio`, `liblgpio-dev` | `0.2.0.0-0ubuntu6`, `0.6-0ubuntu2`, `0.2.0.0-0ubuntu6` | gpiochip0 GPIO backend: Ubuntu 26.04's `/dev/gpiomem` is root:0600, so `LGPIOFactory` is required (also builds `lgpio==0.2.2.0` in the Python 3.11 venv) |
| `python3-rpi-ws281x` | `3.1.0-0ubuntu6` | Freenove `rpi_ledpixel.py` (WS281x RGB LEDs) imported by `main.py` |
| `python3-smbus` | `4.4-2build3` | Freenove `pca9685.py`, `adc.py` (I2C-1: `0x40`, `0x48`) |
| `python3-spidev` | `3.6-1build7` | Freenove `spi_ledpixel.py` |
| `python3-numpy` | `1:2.3.5+ds-3ubuntu1` | Freenove / system Python numerical helpers |
| `python3-opencv` | `4.10.0+dfsg-7ubuntu5` | system-Python vision helpers |

### Audio / ALSA

| Package | Installed version | Role |
|---|---|---|
| `alsa-utils` | `1.2.15.2-1ubuntu1` | `aplay` (R2-D2 playback), `arecord` (mic verification), `amixer` |
| `libportaudio2` | `19.7.0+git20260206.e1b70d33-0ubuntu1` | native PortAudio library |
| `python3-pyaudio` | `0.2.13-1build7` | PyTalk-R2D2 original audio backend (port uses `aplay` instead) |
| `python3-sounddevice` | `0.5.3-1` | optional PortAudio backend; raises `PaErrorCode -9999` on headless Ubuntu without PulseAudio |

### Coral Edge TPU runtime and build tooling

| Package | Installed version | Role |
|---|---|---|
| `dkms` | `3.2.2-1ubuntu1` | DKMS build of `gasket-dkms` against kernel headers |
| `linux-headers-7.0.0-1017-raspi` | `7.0.0-1017.17` | required to build `gasket/1.0` (`gasket.ko.zst`, `apex.ko.zst`) |
| `build-essential` | `12.12ubuntu2.26.04.2` | `gcc` for kernel module and `scripts/coral-check.c` |
| `devscripts`, `debhelper` | `2.26.7`, `13.31ubuntu1` | installed during Coral `.deb` investigation (optional at runtime) |
| `libusb-1.0-0` | `2:1.0.29-2build1` | **actual USB Coral transport** used by `libedgetpu.so.1` |
| `udev` | `259.9-0ubuntu0.1` | `60-libedgetpu1-std.rules`, `60-gasket-dkms.rules` |
| `usbutils` | `1:019-1` | `lsusb`, `lsusb -t` |
| `strace` | `6.19+ds-0ubuntu5` | used to diagnose the apt-over-IPv6 stall (optional at runtime) |

### Storage / diagnostics / utilities

| Package | Installed version | Role |
|---|---|---|
| `smartmontools` | `7.5-2` | SMART health on StarTech SATA SSD (`smartctl -a /dev/sda`) |
| `curl` | `8.18.0-1ubuntu2.9` | downloads Coral `.deb`s, models, `uv` installer |
| `python3-venv` | `3.14.3-0ubuntu2` | system Python venv module (robot runtime uses `uv` + Python 3.11 instead) |

## 2. `.deb` packages installed outside apt (Google Coral apt repo is 404)

Saved in `/home/pi/` on kube6; from
`https://github.com/feranick/libedgetpu/releases/tag/16.0TF2.19.1-1` and
`https://github.com/feranick/gasket-driver/releases/tag/1.0-18.4`:

| File | Installed version | Role |
|---|---|---|
| `libedgetpu1-std_16.0tf2.19.1-1.ubuntu24.04_arm64.deb` | `16.0tf2.19.1-1.ubuntu24.04` | `libedgetpu.so.1` + DFU firmware upload + `plugdev` udev rule |
| `libedgetpu-dev_16.0tf2.19.1-1.ubuntu24.04_arm64.deb` | `16.0tf2.19.1-1.ubuntu24.04` | `/usr/include/edgetpu.h`, `/usr/include/edgetpu_c.h`, `libedgetpu.so` for `coral-check.c` |
| `gasket-dkms_1.0-18.4_all.deb` | `1.0-18.4` | **PCIe/M.2 Coral only**; not needed for the USB Accelerator (installed for completeness / future PCIe Coral) |

Removed during setup: Google's `/etc/apt/sources.list.d/coral-edgetpu.list`
and `/usr/share/keyrings/coral-edgetpu-archive-keyring.gpg` (HTTP 404).

## 3. Non-apt tooling

| Tool | Location | Role |
|---|---|---|
| `uv` 0.14.0 | `~/.local/bin/uv` | manages Python 3.11.18 and `/home/pi/robot-venv` |
| Python 3.11.18 | `~/.local/share/uv/python/cpython-3.11.18-linux-aarch64-gnu` | required by `tflite-runtime==2.14.0` + `numpy==1.26.4` |
| `r2d2_say.py` requirements | `/home/pi/robot-venv` | see `requirements.txt` and `requirements-speech.txt` |

## 4. Pre-existing baseline (not added by this work)

`openssh-server`, `netplan.io`, `wpasupplicant`, `chrony`, `git`, `rsync`,
`tmux`, `vim`, `hdparm`, `parted`, `lvm2`, `mdadm`, `lshw`, `lsof`, `htop`,
`pciutils`, `time`, `wget`, `whiptail`, `patch`, `sudo`, `ubuntu-server-raspi`,
`raspi-utils`, `rpi-eeprom`, `linux-firmware-raspi`, `linux-image-raspi`,
`cloud-init`, `chrony`, etc.

`apt-mark showmanual` on kube6 also lists standard Ubuntu base packages
(`adduser`, `apt`, `bash`, `coreutils`, `libc6`, `systemd` libs, etc.); those
are unchanged from the base image.
