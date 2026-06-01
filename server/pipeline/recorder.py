"""Per-session recording: the locally-stored voices + transcript.

Writes, on the laptop only:
  recordings/<session-id>/audio.wav        raw conversation audio (PCM16 mono)
  recordings/<session-id>/transcript.jsonl one JSON line per transcribed bit:
        {"t": <sec offset>, "text": ..., "state": ..., "speakers": N}
  recordings/<session-id>/meta.json        summary (start, duration, lines)

This is what powers "read back the transcript / play the stored voices" later.
Nothing is uploaded anywhere; it all stays in the recordings/ folder.
"""
from __future__ import annotations

import json
import shutil
import struct
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from .. import config


class SessionRecorder:
    def __init__(self, root: Path) -> None:
        self.session_id = datetime.now().strftime("%Y%m%d-%H%M%S")
        self.dir = root / self.session_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.start_wall = time.time()
        self.start_mono = time.monotonic()
        self._data_bytes = 0
        self._lines = 0

        self._wav = open(self.dir / "audio.wav", "wb")
        self._write_wav_header(0)  # placeholder, patched on close

        self._tx = open(self.dir / "transcript.jsonl", "w", encoding="utf-8")

    # --- audio ---
    def write_audio(self, samples: np.ndarray) -> None:
        if samples.size == 0:
            return
        pcm = np.clip(samples, -1.0, 1.0)
        pcm16 = (pcm * 32767.0).astype("<i2").tobytes()
        self._wav.write(pcm16)
        self._data_bytes += len(pcm16)

    # --- transcript ---
    def write_line(self, text: str, state: str, speakers: int) -> None:
        if not text.strip():
            return
        entry = {
            "t": round(time.monotonic() - self.start_mono, 2),
            "text": text.strip(),
            "state": state,
            "speakers": speakers,
        }
        self._tx.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self._tx.flush()
        self._lines += 1

    # --- lifecycle ---
    def close(self) -> None:
        try:
            self._wav.flush()
            self._patch_wav_sizes()
            self._wav.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._tx.close()
        except Exception:  # noqa: BLE001
            pass
        duration = round(time.monotonic() - self.start_mono, 1)
        meta = {
            "id": self.session_id,
            "start": datetime.fromtimestamp(self.start_wall).isoformat(timespec="seconds"),
            "duration_sec": duration,
            "lines": self._lines,
            "sample_rate": config.SAMPLE_RATE,
        }
        (self.dir / "meta.json").write_text(json.dumps(meta, indent=2))

    # --- WAV header helpers (PCM16 mono) ---
    def _write_wav_header(self, data_len: int) -> None:
        sr = config.SAMPLE_RATE
        byte_rate = sr * config.CHANNELS * config.SAMPLE_WIDTH
        block_align = config.CHANNELS * config.SAMPLE_WIDTH
        self._wav.write(b"RIFF")
        self._wav.write(struct.pack("<I", 36 + data_len))
        self._wav.write(b"WAVE")
        self._wav.write(b"fmt ")
        self._wav.write(struct.pack("<IHHIIHH", 16, 1, config.CHANNELS, sr,
                                    byte_rate, block_align, config.SAMPLE_WIDTH * 8))
        self._wav.write(b"data")
        self._wav.write(struct.pack("<I", data_len))

    def _patch_wav_sizes(self) -> None:
        self._wav.seek(4)
        self._wav.write(struct.pack("<I", 36 + self._data_bytes))
        self._wav.seek(40)
        self._wav.write(struct.pack("<I", self._data_bytes))
        self._wav.seek(0, 2)


def write_sessions_index(root: Path) -> None:
    """Regenerate recordings/sessions.json from all meta.json files (newest first).

    Sessions with no transcribed lines (nothing was said / understood) are not
    worth keeping, so they're deleted rather than indexed."""
    root.mkdir(parents=True, exist_ok=True)
    sessions = []
    if root.exists():
        for meta_path in root.glob("*/meta.json"):
            try:
                meta = json.loads(meta_path.read_text())
            except Exception:  # noqa: BLE001
                continue
            if meta.get("lines", 0) <= 0:
                shutil.rmtree(meta_path.parent, ignore_errors=True)  # drop empties
                continue
            sessions.append(meta)
    sessions.sort(key=lambda m: m.get("start", ""), reverse=True)
    (root / "sessions.json").write_text(json.dumps(sessions, indent=2))
