"""Central configuration for the Shush server.

Everything intelligent runs here on the laptop. The phone is a thin client.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

# --- Networking ---
HOST = os.environ.get("SHUSH_HOST", "0.0.0.0")  # listen on all interfaces (LAN)
PORT = int(os.environ.get("SHUSH_PORT", "8765"))         # WebSocket: live audio
HTTP_PORT = int(os.environ.get("SHUSH_HTTP_PORT", "8766"))  # HTTP: history/playback

# --- Recording (locally-stored voices + transcript) ---
RECORD_ENABLED = os.environ.get("SHUSH_RECORD", "1") != "0"
RECORD_DIR = os.environ.get("SHUSH_RECORD_DIR", "recordings")

# --- Security: shared token for encryption + auth ---
# The stream is AES-256-GCM encrypted with a key derived from this token, and
# the HTTP recordings port requires it too. Resolved from (in order):
#   SHUSH_TOKEN env  ->  .shush_token file  ->  generate a new one and save it.
# Set SHUSH_TOKEN="" (empty) to disable encryption (open/plaintext mode).
def _resolve_token() -> str:
    if os.environ.get("SHUSH_ENCRYPTION") == "0":
        return ""  # explicit opt-out -> plaintext mode
    env = os.environ.get("SHUSH_TOKEN")
    if env:  # non-empty wins (empty string is treated as "not set")
        return env.strip()
    f = Path(__file__).resolve().parent.parent / ".shush_token"
    if f.exists():
        return f.read_text().strip()
    tok = secrets.token_urlsafe(12)  # ~16 chars, secure
    try:
        f.write_text(tok)
        os.chmod(f, 0o600)
    except OSError:
        pass
    return tok


TOKEN = _resolve_token()
ENCRYPTION_ON = bool(TOKEN)

# --- Auto-pairing (trust-on-first-use) ---
# The first device to discover the server can fetch the token once; then pairing
# locks. Delete .shush_paired (or run with SHUSH_REPAIR=1) to allow a new device.
PAIRED_FILE = Path(__file__).resolve().parent.parent / ".shush_paired"
if os.environ.get("SHUSH_REPAIR") == "1" and PAIRED_FILE.exists():
    PAIRED_FILE.unlink()


def pairing_open() -> bool:
    return ENCRYPTION_ON and not PAIRED_FILE.exists()


def mark_paired() -> None:
    try:
        PAIRED_FILE.write_text("paired\n")
    except OSError:
        pass

# --- Audio (must match what the phone sends) ---
SAMPLE_RATE = 16_000        # Hz, mono
SAMPLE_WIDTH = 2            # bytes per sample (PCM16 little-endian)
CHANNELS = 1

# How often the "fast layer" (volume + speaker count) pushes a UI update.
FAST_UPDATE_INTERVAL = 0.1  # seconds

# Speech is segmented into natural PHRASES (cut on silence pauses) rather than
# fixed time chunks, so transcribed lines don't break mid-word. The circle stays
# real-time regardless (that's the separate fast layer).
STT_MIN_UTTERANCE = 0.4     # ignore voiced blips shorter than this (seconds)
STT_PHRASE_GAP = 0.5        # a silence gap this long ends a phrase -> transcribe
STT_MAX_UTTERANCE = 5.0     # force a cut after this long of continuous speech
JUDGE_CONTEXT_SECONDS = 60  # rolling transcript window the judge reasons over

# --- Volume mapping ---
# RMS is mapped from this dBFS floor..ceil onto 0.0..1.0 for the circle.
DBFS_FLOOR = -60.0
DBFS_CEIL = -10.0

# --- Voice activity (simple energy gate) ---
VAD_DBFS_THRESHOLD = -45.0  # above this counts as "someone is talking"

# --- Diarization (live speaker counting via ECAPA embeddings) ---
# Cosine similarity above which two voice samples are the SAME speaker.
# Lower = fewer speakers (merges more); higher = more speakers (splits more).
DIARIZE_SIM_THRESHOLD = 0.25
DIARIZE_MIN_PHRASE_SEC = 0.8   # ignore phrases shorter than this (noisy embeddings)
DIARIZE_MIN_OBS = 2            # a voice must recur this many times before it counts
                               # (filters one-off spurious clusters -> less over-count)

# --- STT ---
# Multilingual faster-whisper model (NOT a .en model) so the app can do
# English / Hungarian / Estonian etc. Size chosen by benchmark.
WHISPER_MODEL = os.environ.get("SHUSH_WHISPER_MODEL", "medium")
WHISPER_DEVICE = os.environ.get("SHUSH_WHISPER_DEVICE", "auto")  # auto|cuda|cpu
WHISPER_COMPUTE = os.environ.get("SHUSH_WHISPER_COMPUTE", "float16")
DEFAULT_LANGUAGE = os.environ.get("SHUSH_LANGUAGE", "en")  # per-client override
# languages the app offers (code -> display); kept in sync with the Android picker
SUPPORTED_LANGUAGES = {"en": "English", "hu": "Hungarian", "et": "Estonian"}

# --- Judge (Ollama) ---
OLLAMA_URL = os.environ.get("SHUSH_OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("SHUSH_OLLAMA_MODEL", "llama3.2:3b")
JUDGE_INTERVAL = 0.5        # seconds between judge passes (don't hammer the LLM)

# --- Fast acoustic "heat" layer (instant, no words needed) ---
# ADAPTIVE: instead of fixed volume thresholds (which depend on mic gain and on
# how loud a person normally is), we track a rolling BASELINE of the speaker's
# typical level and react to how far the current level RISES ABOVE that baseline.
# This auto-calibrates to any microphone and treats steady-loud talkers as normal
# (their baseline rises with them) — only a genuine escalation above one's own
# norm trips the amber. Content (hateful vs. merely loud) is the judge's job.
ACOUSTIC_BASELINE_TC = 25.0     # baseline time-constant in seconds (slow EMA)
ACOUSTIC_REL_RISE = 0.16        # level this far above personal baseline = tense
ACOUSTIC_MIN_LEVEL = 0.32       # ignore anything quieter (room noise floor)
