#!/usr/bin/env bash
# Idempotent-ish bootstrap of the kube6 R2-D2 robot stack on Ubuntu 26.04 arm64.
# Run as user `pi` with passwordless sudo.
set -euo pipefail

REPO_DIR="${REPO_DIR:-$HOME/github.com/kube6-r2d2}"
MODEL_DIR="${MODEL_DIR:-$HOME/robot/models}"
VENV_DIR="${VENV_DIR:-$HOME/robot-venv}"
LIBEDGETPU_VER="16.0TF2.19.1-1"
GASKET_VER="1.0-18.4"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "==> System packages"
# ForceIPv4 avoids a multi-minute stall on kube6's IPv6 route to archive.ubuntu.com.
sudo apt-get -o Acquire::ForceIPv4=true update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get -o Acquire::ForceIPv4=true install -y -qq $(grep -v '^#' "$REPO_DIR/system-packages.txt" | grep -v '^$')

echo "==> Boot config (camera needs full start4.elf firmware, not start4cd.elf)"
# gpu_mem=16 selects start_cd firmware with no VCHIQ camera/ISP services.
BOOT_CFG="/boot/firmware/config.txt"
if grep -q '^gpu_mem=' "$BOOT_CFG"; then
  if ! grep -q '^gpu_mem=128$' "$BOOT_CFG"; then
    sudo cp -a "$BOOT_CFG" "${BOOT_CFG}.bak.$(date +%Y%m%d-%H%M%S)"
    sudo sed -i 's/^gpu_mem=.*/gpu_mem=128/' "$BOOT_CFG"
    echo "Updated gpu_mem to 128 (backup saved); reboot required for camera."
  fi
else
  echo 'gpu_mem=128' | sudo tee -a "$BOOT_CFG" >/dev/null
fi

echo "==> Coral Edge TPU runtime (community fork; Google's apt repo is 404)"
curl -fL -o "$WORK_DIR/libedgetpu1-std.deb" \
  "https://github.com/feranick/libedgetpu/releases/download/${LIBEDGETPU_VER}/libedgetpu1-std_16.0tf2.19.1-1.ubuntu24.04_arm64.deb"
curl -fL -o "$WORK_DIR/libedgetpu-dev.deb" \
  "https://github.com/feranick/libedgetpu/releases/download/${LIBEDGETPU_VER}/libedgetpu-dev_16.0tf2.19.1-1.ubuntu24.04_arm64.deb"
sudo dpkg -i "$WORK_DIR/libedgetpu1-std.deb" "$WORK_DIR/libedgetpu-dev.deb"
sudo usermod -a -G plugdev pi

# gasket-dkms is ONLY needed for PCIe/M.2 Coral. The USB Accelerator uses
# libusb via libedgetpu directly; install gasket-dkms only if you add PCIe Coral.
if [[ "${INSTALL_GASKET:-0}" == "1" ]]; then
  curl -fL -o "$WORK_DIR/gasket-dkms.deb" \
    "https://github.com/feranick/gasket-driver/releases/download/${GASKET_VER}/gasket-dkms_${GASKET_VER}_all.deb"
  sudo dpkg -i "$WORK_DIR/gasket-dkms.deb"
  sudo modprobe gasket && sudo modprobe apex
fi

echo "==> Python 3.11 venv via uv"
if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
export PATH="$HOME/.local/bin:$PATH"
uv python install 3.11
uv venv "$VENV_DIR" --python 3.11
uv pip install --python "$VENV_DIR/bin/python" -r "$REPO_DIR/requirements.txt"
if [[ "${INSTALL_SPEECH:-0}" == "1" ]]; then
  uv pip install --python "$VENV_DIR/bin/python" -r "$REPO_DIR/requirements-speech.txt"
fi

echo "==> Models"
mkdir -p "$MODEL_DIR"
curl -fL -o "$MODEL_DIR/efficientdet_lite0_320_ptq_edgetpu.tflite" \
  https://raw.githubusercontent.com/google-coral/test_data/master/efficientdet_lite0_320_ptq_edgetpu.tflite
curl -fL -o "$MODEL_DIR/coco_labels.txt" \
  https://raw.githubusercontent.com/google-coral/test_data/master/coco_labels.txt
curl -fL -o "$MODEL_DIR/parrot.jpg" \
  https://raw.githubusercontent.com/google-coral/test_data/master/parrot.jpg

echo "==> Coral check"
gcc -o "$WORK_DIR/coral-check" "$REPO_DIR/scripts/coral-check.c" -ledgetpu
sudo "$WORK_DIR/coral-check" || echo "WARNING: Coral USB accelerator not detected"

echo "==> Smoke test (parrot.jpg, dry run)"
"$VENV_DIR/bin/python" "$REPO_DIR/scripts/tpu_detect.py" \
  --image "$MODEL_DIR/parrot.jpg" \
  --model "$MODEL_DIR/efficientdet_lite0_320_ptq_edgetpu.tflite" \
  --labels "$MODEL_DIR/coco_labels.txt"

echo "==> Done. Try: $VENV_DIR/bin/python -m kube6_r2d2.follow --dry-run -v"
