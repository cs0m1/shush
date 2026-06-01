#!/usr/bin/env bash
# One-shot setup for the Shush laptop server — works on GPU or CPU machines.
set -e
cd "$(dirname "$0")"

echo "==> creating virtual environment (.venv)"
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip >/dev/null

echo "==> installing core (websockets, numpy, requests, zeroconf)"
pip install -r server/requirements.txt

echo "==> installing speech-to-text (faster-whisper)"
pip install faster-whisper

echo "==> installing diarization stack (torch, speechbrain) — CPU build is fine"
pip install torch torchaudio speechbrain || echo "   (diarization optional; speaker counting falls back to a pitch heuristic)"

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "==> NVIDIA GPU detected — installing CUDA runtime libs for GPU transcription"
  pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 || echo "   (GPU libs failed; will run on CPU)"
else
  echo "==> no NVIDIA GPU — will transcribe on CPU (set SHUSH_WHISPER_MODEL=small for speed)"
fi

echo
echo "Setup done. Next:"
echo "  1) (optional, for the smart verdict)  ollama serve  &&  ollama pull llama3.2:3b"
echo "  2) start the server:                  ./run_server.sh"
echo "  3) open the app on your phone — it finds this server automatically on the same WiFi."
