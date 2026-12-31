#!/usr/bin/env bash
# Train the custom "hey R2-D2" openWakeWord model for the kube6 robot.
#
# Runs on an x86_64 desktop (no GPU needed, just slow). Everything — venv,
# cloned repos, datasets, generated clips, trained models — lives under
# $DATA (default ~/.local/share/kube6-wakeword), NOT in this repo, so the
# repo stays lean. Every step is resumable: rerun this script after a failure
# and it continues where it left off.
#
# The trained model lands at $DATA/my_custom_model/hey_r2d2.onnx (~300 KB).
# Deploy it to the robot with:
#   scp $DATA/my_custom_model/hey_r2d2.onnx kube6:/home/pi/robot/models/
#
# Usage: bash train_hey_r2d2.sh [DATA_DIR]

set -uo pipefail   # deliberately no -e: known-fragile steps are tolerated

DATA="${1:-$HOME/.local/share/kube6-wakeword}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
mkdir -p "$DATA"
cd "$DATA"

LOG() { echo "[$(date '+%H:%M:%S')] $*"; }

# ---------------------------------------------------------------- 1. venv ----
# Python 3.11: the training stack is pinned to 2023-era releases.
if [ ! -x "$DATA/venv/bin/python" ]; then
  LOG "creating python 3.11 venv at $DATA/venv"
  uv venv --python 3.11 "$DATA/venv"
fi
PY="$DATA/venv/bin/python"

if [ ! -e "$DATA/venv/.deps-installed" ]; then
  LOG "installing training dependencies (CPU torch first)"
  uv pip install --python "$PY" --index-url https://download.pytorch.org/whl/cpu torch torchaudio
  uv pip install --python "$PY" \
    openwakeword==0.6.0 espeak-phonemizer webrtcvad==2.0.10 \
    mutagen==1.47.0 torchinfo==1.8.0 torchmetrics==1.2.0 \
    speechbrain==0.5.14 audiomentations==0.33.0 torch-audiomentations==0.11.0 \
    acoustics==0.2.6 pronouncing==0.2.0 deep-phonemizer==0.0.19 \
    datasets pyyaml tqdm scipy onnx onnxruntime || true
  # tflite-runtime is optional here (x86_64 cp311 wheel); only needed for the
  # final .tflite export, which we skip on purpose — the robot uses the .onnx.
  uv pip install --python "$PY" tflite-runtime==2.14.0 || true
  # The 2023-era pins predate NumPy 2.x; force the 1.26 line last.
  uv pip install --python "$PY" "numpy==1.26.4"
  touch "$DATA/venv/.deps-installed"
fi

# openwakeword.data imports the 2019-era `acoustics` package, which uses
# removed numpy aliases (np.float etc.). Patch them if the import fails.
if ! "$PY" -c "import openwakeword.data" >/dev/null 2>&1; then
  LOG "patching legacy numpy aliases in acoustics"
  find "$DATA/venv/lib" -path "*/site-packages/acoustics/*.py" -exec \
    sed -i 's/np\.float(/float(/g; s/np\.int(/int(/g; s/np\.bool(/bool(/g; s/np\.object(/object(/g' {} +
fi
"$PY" -c "import openwakeword.data" >/dev/null 2>&1 \
  && LOG "openwakeword.data imports OK" \
  || LOG "WARNING: openwakeword.data still fails to import — generation may break"

# ------------------------------------------------- 2. piper sample source ----
if [ ! -d "$DATA/piper-sample-generator" ]; then
  LOG "cloning dscripka/piper-sample-generator"
  git clone -q https://github.com/dscripka/piper-sample-generator "$DATA/piper-sample-generator"
fi
mkdir -p "$DATA/piper-sample-generator/models"
# train.py calls generate_samples() without a model argument, so the fork's
# default name (models/en-us-libritts-high.pt, 904 speakers) is required.
if [ ! -f "$DATA/piper-sample-generator/models/en-us-libritts-high.pt" ]; then
  LOG "downloading LibriTTS-high generator (255 MB)"
  curl -L -C - --retry 5 -o "$DATA/piper-sample-generator/models/en-us-libritts-high.pt" \
    "https://github.com/rhasspy/piper-sample-generator/releases/download/v1.0.0/en-us-libritts-high.pt"
fi

# openWakeWord runtime models (melspectrogram + embedding) for the fresh venv
"$PY" -c "import openwakeword; openwakeword.utils.download_models()" >/dev/null 2>&1 \
  && LOG "openwakeword runtime models present" \
  || LOG "WARNING: download_models failed — check venv"

# ------------------------------------------------------------- 3. datasets ----
command -v ffmpeg >/dev/null && LOG "ffmpeg found (FMA mp3 decode will work)" \
  || LOG "no ffmpeg on PATH — FMA streaming may fail (audioset still covers backgrounds)"

"$PY" "$REPO/training/wakeword/download_backgrounds.py" "$DATA"

for f in "openwakeword_features_ACAV100M_2000_hrs_16bit.npy" "validation_set_features.npy"; do
  if [ ! -f "$DATA/$f" ]; then
    LOG "downloading $f (17.3 GB / 185 MB — resumable)"
    curl -L -C - --retry 10 --retry-delay 5 -o "$DATA/$f" \
      "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/$f" \
      || LOG "WARNING: $f download incomplete — rerun to resume"
  fi
done

# -------------------------------------------------------------- 4. training ----
cp "$REPO/training/wakeword/hey_r2d2.yml" "$DATA/hey_r2d2.yml"
OWW_TRAIN="$("$PY" -c 'import openwakeword.train as t; print(t.__file__)')"
LOG "training entry point: $OWW_TRAIN"

LOG "step 1/3: generating synthetic clips (slowest step on CPU)"
"$PY" "$OWW_TRAIN" --training_config "$DATA/hey_r2d2.yml" --generate_clips

LOG "step 2/3: augmenting clips (background mixing + reverb)"
"$PY" "$OWW_TRAIN" --training_config "$DATA/hey_r2d2.yml" --augment_clips

LOG "step 3/3: training model (30000 steps)"
# The final .tflite export needs TensorFlow, which we do not install; the
# .onnx is exported BEFORE that step, so a non-zero exit here is usually fine.
"$PY" "$OWW_TRAIN" --training_config "$DATA/hey_r2d2.yml" --train_model \
  || LOG "train_model exited non-zero (expected if it failed only at the tflite export)"

LOG "artifacts:"
ls -la "$DATA/my_custom_model/" 2>/dev/null || true
if [ -f "$DATA/my_custom_model/hey_r2d2.onnx" ]; then
  LOG "SUCCESS: $DATA/my_custom_model/hey_r2d2.onnx"
  LOG "deploy with: scp $DATA/my_custom_model/hey_r2d2.onnx kube6:/home/pi/robot/models/"
else
  LOG "no hey_r2d2.onnx yet — check the log above and rerun (all steps resume)"
fi
