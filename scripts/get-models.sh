#!/usr/bin/env bash
# Download the free local models (about 0.8 GB to download, 2.5 GB unpacked) into models/.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models && cd models
base=https://github.com/k2-fsa/sherpa-onnx/releases/download
for f in \
  asr-models/sherpa-onnx-whisper-base.en \
  asr-models/sherpa-onnx-whisper-small.en \
  asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 \
  tts-models/vits-piper-en_US-libritts_r-medium
do
  [ -d "$(basename "$f")" ] || { echo "$f"; curl -fL "$base/$f.tar.bz2" | tar xj; }
done
[ -f silero_vad.onnx ] || curl -fLO "$base/asr-models/silero_vad.onnx"
