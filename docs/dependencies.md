# Dependency matrix (kube6)

All versions verified on kube6: Ubuntu 26.04.1 (`resolute`) arm64, kernel
`7.0.0-1017-raspi`, system Python 3.14.4, robot venv Python 3.11.18. For the
audited list of every apt package and `.deb` actually installed on kube6 (with
versions), see [system-packages.md](system-packages.md).

## 1. OS / kernel / boot

| Item | Value | Why |
|---|---|---|
| OS | Ubuntu 26.04.1 arm64 | fleet baseline |
| Kernel | `7.0.0-1017-raspi` | matches installed `linux-headers-7.0.0-1017-raspi` for DKMS |
| Boot config | `over_voltage=6`, `arm_freq=2000`, `gpu_mem=128` | fleet tuning + camera override; `gpu_mem=16` forces `start_cd` firmware without VCHIQ camera/ISP services. 2.0 GHz verified under 4-core load, `throttled=0x0` |
| Wi-Fi | `wlan0` static `192.168.0.66` (`/etc/netplan/50-cloud-init.yaml`) | only network link; `disable-wifi`/`disable-bt` omitted |
| Storage | StarTech USB3S2SAT3CB (`14b0:0206`) + 250 GB SATA SSD | replaces failed JMS583 NVMe enclosure (UAS resets); avoid all JMicron bridges on Pi 4 USB3 boot |
| NTP | required before TLS calls | stale Sept 16 timestamp on boot, corrected in ~3–5 min |

## 2. System apt packages (`system-packages.txt`)

| Package | Used by | Notes |
|---|---|---|
| `python3-pyqt5` | Freenove `Code/Server/main.py -n` | headless still requires `QApplication`; run with `QT_QPA_PLATFORM=offscreen` if no display |
| `python3-picamera2`, `python3-libcamera` | Freenove `camera.py` | OV5647 CSI camera; system Python only |
| `rpicam-apps`, `v4l-utils` | `RpicamRawSource`, camera checks | Ubuntu's `rpicam-vid` 1.11.1 has no `--fmt`/`--pixel-format`; `--codec yuv420` streams raw I420 to the Python 3.11 venv, converted to RGB with numpy. `v4l2-ctl` for V4L2 checks |
| `python3-gpiozero`, `python3-lgpio`, `python3-rpi-lgpio`, `liblgpio-dev` | Freenove `ultrasonic.py`, `infrared.py`; `ChassisDriver` | HC-SR04 + IR line sensors via `LGPIOFactory` on `/dev/gpiochip0` (Ubuntu 26.04's `/dev/gpiomem` is root:0600); `liblgpio-dev` also lets `uv` build `lgpio` for Python 3.11 |
| `python3-rpi-ws281x` | Freenove `rpi_ledpixel.py` via `main.py` | WS281x RGB LEDs |
| `python3-smbus`, `python3-spidev` | Freenove `pca9685.py`, `adc.py`, `spi_ledpixel.py` | I2C-1 (`0x40` PCA9685, `0x48` ADS7830), SPI |
| `device-tree-compiler` | camera/ISP diagnosis (`dtc`) | inspecting `.dtbo` overlays in `/boot/firmware/current/overlays` |
| `python3-numpy`, `python3-opencv` | Freenove + vision helpers | system Python |
| `alsa-utils`, `libportaudio2`, `python3-pyaudio`, `python3-sounddevice` | `r2d2_say.py`, capture checks | `aplay`/`arecord` are the primary ALSA path; PortAudio/sounddevice raises `PaErrorCode -9999` on headless Ubuntu without PulseAudio, so it's optional (`--backend sounddevice`) |
| `dkms`, `build-essential`, `udev`, `curl`, `libusb-1.0-0` | Coral runtime + installer | `libusb-1.0-0` is the actual USB Coral transport |
| `smartmontools` | SSD health checks | SMART PASSED baseline |

## 3. Coral Edge TPU runtime

**Important:** Google's `coral-edgetpu-stable` apt repository now returns HTTP
404 (Google archived Coral in 2026). Use the maintained community builds:

| Artifact | Version | Purpose |
|---|---|---|
| `libedgetpu1-std_16.0tf2.19.1-1.ubuntu24.04_arm64.deb` | 16.0TF2.19.1-1 | `libedgetpu.so.1` + udev rules (`plugdev`) |
| `libedgetpu-dev_16.0tf2.19.1-1.ubuntu24.04_arm64.deb` | 16.0TF2.19.1-1 | `/usr/include/edgetpu_c.h` for `scripts/coral-check.c` |
| `gasket-dkms_1.0-18.4_all.deb` (feranick/gasket-driver) | 1.0-18.4 | **PCIe/M.2 Coral only**; the USB Accelerator talks over libusb and needs no kernel driver |

Source: `https://github.com/feranick/libedgetpu/releases/tag/16.0TF2.19.1-1`
and `https://github.com/feranick/gasket-driver/releases/tag/1.0-18.4`.

Device lifecycle: `1a6e:089a` (DFU 1.01, declares 896 mA, `Driver=[none]`)
→ `edgetpu_create_delegate()` loads firmware → re-enumerates as `18d1:9302`
Google Inc. Add `pi` to `plugdev` for non-root access.

Power caution: Coral (896 mA) + bus-powered SATA SSD + CSI camera + any USB
mic share the Pi 4 USB budget. This is **observed, not theoretical**: on
2026-12-31 the Pi took three hard resets during the speech listener's
model-load disk bursts (one corrupted a `git pull` in flight — 11 empty git
objects; recovered by re-cloning). `max_usb_current=1` is set in
`/boot/firmware/config.txt` (CanaKit 5.1 V/3.5 A PSU) and a full 60 s live
listener run then survived, but later bursts still browned out — use a
**powered USB 3 hub for the SSD/Coral** before relying on the robot. The
`systemd/kube6-listener.service` unit keeps models resident so cold-load
bursts happen once per boot, not per run. Also note: the USB mic's ALSA card
number shifts between boots (the listener auto-detects it), and its `Mic`
gain resets to 0 % unless persisted with `sudo alsactl store`.

## 4. Python 3.11 venv (`requirements.txt`)

Managed by `uv` (installed to `~/.local/bin/uv`) at `/home/pi/robot-venv`.

| Package | Version | Why pinned |
|---|---|---|
| `tflite-runtime` | `2.14.0` | last release with aarch64 Linux wheels; Python 3.8–3.11 only |
| `numpy` | `1.26.4` | `tflite-runtime 2.14.0` C extension is built against NumPy 1.x; NumPy 2.x fails with `_ARRAY_API not found` |
| `Pillow` | 13.x | JPEG decode / resize for detector input |
| `gpiozero` | 2.x | pure-Python wheel; mirrors system package for chassis driver |
| `lgpio` | `0.2.2.0` | built against `liblgpio-dev`; provides `LGPIOFactory` for gpiozero on Ubuntu 26.04 |
| `smbus2` | 0.6.x | pure-Python I2C API used via `compat/smbus.py` shim for Freenove's `import smbus` (0.6 removed `SMBusWrapper`) |
| (optional) `sounddevice` | 0.5.x | Only for `--backend sounddevice`; `aplay` is used by default on headless Ubuntu |

Optional `requirements-speech.txt` — **installed and verified 2026-12-31**
(capture hardware is present: DUNGZDUZ Mini USB Mic, ASIN `B0CNVZ27YH`, TI
PCM2902 codec `08bb:2902`, ALSA card 3 `USB PnP Sound Device`; `Mic` control at
50 % gain — speech ~−12 to −26 dBFS over a ~−44 dBFS floor, no 1 kHz USB whine):

| Package | Version | Notes |
|---|---|---|
| `faster-whisper` | `1.2.1` | replaces archived Mozilla DeepSpeech (TF1.x / Python 3.6–3.8); `base.en` int8 transcribes a 6 s / 16 kHz clip in 5.4 s on the Pi 4 CPU (model loads ~16 s, downloads from Hugging Face on first run); use `vad_filter=True` in the listener to skip silence |
| `openwakeword` | `0.6.0` | `hey_jarvis` scores 0.995 on speech / 0.001 on the noise floor. **The wheel ships no models**: run `openwakeword.utils.download_models(model_names=["hey_jarvis_v0.1"])` (GitHub assets) and construct `Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")` — the default `Model()` fails because `tflite-runtime` (kept for the Coral detector) is importable and openwakeword then looks for `.tflite` assets that are not in the wheel |
| pulled in by the above | `ctranslate2`, `onnxruntime`, `scipy`, `tokenizers`, `av`, … | all have aarch64 wheels; `numpy` stays 1.26.4 |

## 5. Models / data

| File | Source | Size |
|---|---|---|
| `efficientdet_lite0_320_ptq_edgetpu.tflite` | `google-coral/test_data` raw | 5.7 MB |
| `coco_labels.txt` | `google-coral/test_data` raw (0-based; index 0 = `person`) | 661 B |
| `parrot.jpg` | `google-coral/test_data` raw (smoke test) | 583 KB |
| `sounds/*.wav` (31 phonemes) | `flakeman2/PyTalk-R2D2` | 22050 Hz, 16-bit mono |

Verified TPU performance: ~70–80 ms dummy invoke, ~96 ms real `parrot.jpg`
detection (`bird` @ 0.88), 0 UAS/I/O errors on SSD.

## 6. Freenove chassis code

- Repo: `https://github.com/Freenove/Freenove_4WD_Smart_Car_Kit_for_Raspberry_Pi.git` at upstream `a49db4b` (fast-forwarded from `faa05be`).
- Local commit `2ad3cc1` in `flakeman2`'s working clone inverts duty signs in
  `Code/Server/motor.py` `Ordinary_Car.set_motor_model()` for kube6's chassis
  wiring; saved diff at `/home/pi/motor-direction.patch`.
- Do **not** run `Code/setup.py`: it prompts interactively for a camera model,
  rewrites `/boot/firmware/config.txt`, and calls `sudo pip3` (blocked by
  PEP 668 on Ubuntu 26.04). Install dependencies via apt/venv instead.
- `Code/Server/main.py -n` / `-t` is upstream-native headless mode (the 2021
  `flakeman2` fork's headless CLI patch is obsolete); only `input_navigation.py`
  remains fork-only.
- `main.py` creates `params.json` on first run (`Connect_Version`, `Pcb_Version`,
  `Pi_Version`); on kube6 use `2`, `1`, `1` and `QT_QPA_PLATFORM=offscreen`.
  Python 3.14 changed Linux's default multiprocessing start method to
  `forkserver`, which cannot pickle the PyQt `mywindow` object when starting
  LED/camera processes — `kube6_r2d2` bypasses `main.py` and imports the
  Freenove modules directly. To run `main.py`, add
  `multiprocessing.set_start_method("fork", force=True)` at the top.
- `parameter.py` resolves `params.json` relative to the **current working
  directory**, so any script importing Freenove modules that use
  `ParameterManager` (`adc.py`) must run from `Code/Server` (or copy/symlink
  `params.json` next to it). `motor.py`/`ultrasonic.py`/`infrared.py` do not
  need it.
- The onboard ADS7830 ADC (I2C `0x48`, `adc.py`) reads the chassis battery
  rail on channel 2 (× 3 for PCB v1) — use it as the first motor-bench
  diagnostic: a 0.0 V rail means the H-bridges have no supply and no PWM value
  will move a wheel (kube6's cells were dead/missing on 2026-12-31; expect
  ~7.4 V for a 2S 18650 pack).

## 7. External services (optional)

- kagent 1.0.1 + Substrate 1.0.0 on the cluster: no Coral provider exists.
  Use kagent only for high-level intent via a LAN-only MCP bridge or A2A 1.0
  client through the Traefik-gated `/mcp` and `/a2a` routes; wait for NTP sync
  before any HTTPS call. Never widen the kagent controller's ClusterIP Service.
