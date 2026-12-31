# kube6-r2d2

Local follow-me R2-D2 robot for **kube6** (standalone Raspberry Pi 4 Model B,
Ubuntu 26.04 arm64), built on the Freenove 4WD Smart Car Kit with a Coral USB
Edge TPU and the 2022 `PyTalk-R2D2` phoneme voice.

Everything real-time runs **locally on kube6** over Wi-Fi (`192.168.0.66`):
CSI camera → Coral Edge TPU person detection → proportional steering/throttle →
Freenove PCA9685 motors, with the HC-SR04 ultrasonic sensor as a hard stop
interlock, plus R2-D2 chirps on acquisition/loss. The cluster's kagent is
optional and intentionally kept out of the control loop.

See [docs/dependencies.md](docs/dependencies.md) for the complete dependency
matrix, [docs/system-packages.md](docs/system-packages.md) for the exact apt
packages and `.deb`s installed on kube6, and
[raspberry-pi-dramble/docs/kube6.md](https://github.com/flakeman2/raspberry-pi-dramble/blob/master/docs/kube6.md)
for the full hardware/BOM, storage post-mortem, tuning, and roadmap.

## Layout

| Path | Purpose |
|---|---|
| `kube6_r2d2/detector.py` | EfficientDet-Lite0 320 int8 Edge TPU inference + COCO decoding |
| `kube6_r2d2/camera.py` | `rpicam-vid --codec yuv420` raw frame source (I420→RGB in numpy) + still-image source for tests |
| `kube6_r2d2/controller.py` | Proportional follow controller + Freenove chassis driver + safety interlock |
| `kube6_r2d2/follow.py` | Main CLI loop + debounced R2-D2 voice events |
| `kube6_r2d2/listener.py` | Speech listener: `hey jarvis` wake word → utterance capture → `faster-whisper` STT → local intent table → R2-D2 reply (no motor control) |
| `training/wakeword/` | Parked recipe to train a custom `hey R2-D2` openWakeWord model (not needed while `hey_jarvis` is used) |
| `r2d2_say.py` | Port of `flakeman2/PyTalk-R2D2` to Python 3 (`sounddevice`/`aplay`) |
| `sounds/*.wav` | 29 R2-D2 phonemes, 22050 Hz 16-bit mono (MIT, see `LICENSE-PyTalk-R2D2`) |
| `compat/smbus.py` | `smbus` → `smbus2` shim so Freenove modules load in the Python 3.11 venv |
| `scripts/install-kube6.sh` | Full bootstrap (apt, Coral runtime, uv venv, models, self-test) |
| `scripts/coral-check.c` | `libedgetpu` device enumeration + delegate open check |
| `scripts/tpu_detect.py` | Single-image TPU detection smoke test |
| `systemd/kube6-follow-me.service` | Optional autostart unit |
| `requirements.txt` | Python 3.11 venv requirements |
| `requirements-speech.txt` | Optional local STT/wake-word requirements |
| `system-packages.txt` | Ubuntu 26.04 arm64 apt packages |

## Hardware

- Raspberry Pi 4 Model B Rev 1.1, 4 GB; Ubuntu 26.04.1, kernel `7.0.0-1017-raspi`
- Boot/root: 250 GB SATA SSD behind StarTech USB3S2SAT3CB (`14b0:0206`, ASM1153E)
- Freenove 4WD chassis: PCA9685 (`i2c-1`, `0x40`), ADS7830 (`0x48`), HC-SR04
  (`GPIO 27` trigger / `22` echo), 3× IR line sensors (`GPIO 14/15/23`),
  OV5647 CSI camera (`/dev/video0`, `unicam-image`; requires `gpu_mem=128`)
- Coral USB Accelerator (`1a6e:089a` DFU → `18d1:9302` runtime, ~896 mA)
- Audio out: Pi 3.5 mm jack (`bcm2835_headpho`) or HDMI
- **Mic input:** Pi 4's 3.5 mm jack is **output-only** (no ADC). A 3.5 mm
  analog mic whose USB connector is power-only will *not* enumerate. Speech
  input requires a USB audio capture device (e.g. CM108 USB sound card with
  mic input) or a native USB microphone. `arecord -l` must list a capture
  device before enabling STT.

Fleet tuning active on kube6: `over_voltage=6`, `arm_freq=2000`, with
`gpu_mem=128` **overriding** the fleet default `gpu_mem=16` — `gpu_mem=16`
loads the cut-down `start_cd` firmware, which has no VCHIQ camera/ISP services
(`bcm2835_mmal_vchiq: Failed to open VCHI service connection (status=-22)`) and
leaves libcamera with no cameras. `dtoverlay=disable-wifi`/`disable-bt` are
deliberately **omitted** (wlan0 is the only link).

## Install

```bash
git clone https://github.com/flakeman2/kube6-r2d2.git ~/github.com/kube6-r2d2
cd ~/github.com/kube6-r2d2
./scripts/install-kube6.sh
```

The script installs apt packages, the community `libedgetpu` runtime (Google's
`coral-edgetpu-stable` apt repo now returns 404), Python 3.11 via `uv` in
`~/robot-venv`, downloads the EfficientDet-Lite0 Edge TPU model and COCO
labels, verifies the TPU, and runs a detection smoke test on `parrot.jpg`.

Freenove upstream library is expected at
`~/github.com/Freenove_4WD_Smart_Car_Kit_for_Raspberry_Pi` (see
[raspberry-pi-dramble/docs/kube6.md](https://github.com/flakeman2/raspberry-pi-dramble/blob/master/docs/kube6.md)
for the fast-forward and motor-direction patch).

## Usage

```bash
VENV=~/robot-venv/bin/python

# Verify Coral TPU enumeration / DFU firmware load
sudo gcc -o /tmp/coral-check scripts/coral-check.c -ledgetpu && sudo /tmp/coral-check

# Single-image detection (no motors)
$VENV scripts/tpu_detect.py --image ~/robot/models/parrot.jpg

# Offline controller + detector test on a still image (no GPIO touched)
$VENV -m kube6_r2d2.follow --dry-run --image ~/robot/models/parrot.jpg -v

# Live follow-me (CSI camera + motors + voice)
$VENV -m kube6_r2d2.follow -v

# Always-on speech listener: "hey jarvis" -> utterance -> STT -> intent -> R2-D2 reply
$VENV -m kube6_r2d2.listener -v

# Offline listener test against a recorded 16 kHz mono clip
$VENV -m kube6_r2d2.listener --wav /tmp/mic_speech.wav --once -v

# R2-D2 speech output
$VENV r2d2_say.py "hello there"
$VENV r2d2_say.py --list-devices
```

Optional autostart:

```bash
sudo cp systemd/kube6-follow-me.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now kube6-follow-me
```

## Safety and behavior

- The front ultrasonic reading is checked **before** every motor command.
  Distance ≤ `--stop-distance-cm` (default 28 cm) or a missing echo (`None`)
  stops the motors immediately.
- If the person box leaves the frame, the controller coasts to a stop after
  `--lost-timeout-s` (default 1.5 s) rather than spinning indefinitely.
- Steering is proportional to the person's horizontal offset from frame
  center; forward duty decreases as the person's bounding box grows.
- Always test with `--dry-run` and the robot elevated before enabling drive.

## Speech input (when a USB capture device is attached)

1. Verify capture: `arecord -l`, `arecord -D plughw:<card>,0 -f S16_LE -r 16000 -d 3 /tmp/test.wav`
2. Install `requirements-speech.txt` into `~/robot-venv`.
3. Use `openWakeWord` for low-latency wake phrase detection, then
   `faster-whisper` (small/base int8) for local STT, and feed intent to the
   local controller or optionally to the LAN-only kagent MCP/A2A bridge.
   `docs/kube6.md` in `raspberry-pi-dramble` covers the kagent boundary.

## Attribution

`r2d2_say.py` and `sounds/*.wav` are ported from
[flakeman2/PyTalk-R2D2](https://github.com/flakeman2/PyTalk-R2D2) (MIT,
(c) 2015 SCHOCH Hugo); phonemes extracted from Leylosh's Scratch project
766189. Model: EfficientDet-Lite0 320 PTQ Edge TPU from `google-coral/test_data`.
Chassis drivers: Freenove 4WD Smart Car Kit upstream `a49db4b` + kube6 motor
sign inversion.
