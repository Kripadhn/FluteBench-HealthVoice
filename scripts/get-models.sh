#!/usr/bin/env bash
# Download the free local models (about 1.5 GB to download, 3.7 GB unpacked) into models/.
# With --language-models, also the two that read and review (4.6 GB more), from Docker Hub.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models && cd models
base=https://github.com/k2-fsa/sherpa-onnx/releases/download
for f in \
  asr-models/sherpa-onnx-whisper-base.en \
  asr-models/sherpa-onnx-whisper-small.en \
  asr-models/sherpa-onnx-whisper-turbo \
  asr-models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8 \
  tts-models/vits-piper-en_US-libritts_r-medium \
  tts-models/vits-piper-en_GB-vctk-medium
do
  [ -d "$(basename "$f")" ] || { echo "$f"; curl -fL "$base/$f.tar.bz2" | tar xj; }
done
[ -f silero_vad.onnx ] || curl -fLO "$base/asr-models/silero_vad.onnx"

[ "${1:-}" = "--language-models" ] || exit 0
get() { # Docker Hub repository, SHA-256 of the file, name to save it as
  [ -f "$3" ] && return
  echo "$3"
  token=$(curl -fsSL "https://auth.docker.io/token?service=registry.docker.io&scope=repository:$1:pull" |
    sed 's/.*"token":"\([^"]*\)".*/\1/')
  curl -fL -H "Authorization: Bearer $token" "https://registry-1.docker.io/v2/$1/blobs/sha256:$2" -o "$3.part"
  echo "$2  $3.part" | sha256sum -c
  mv "$3.part" "$3"
}
get ai/qwen3 3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597 qwen3-4b-instruct-2507-q4_k_m.gguf
get ai/granite-4.0-micro c65ae1b255525e2872190853eb5a12a820d9dadf0408c5c01c2d1b5aee80b90f granite-4.0-micro-q4_k_m.gguf
