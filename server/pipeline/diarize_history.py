"""Accurate post-session diarization with pyannote (batch).

Runs once when a recording session ends: takes the session's audio.wav, figures
out who-spoke-when, writes diarization.json, and labels each transcript line
with a speaker (A, B, C ...). This powers accurate speaker labels in the history
/ playback view — distinct from the fast live counter in diarize.py.

Requires a Hugging Face token (HF_TOKEN env var) AND that the account has
accepted the model terms for pyannote/speaker-diarization-3.1 and
pyannote/segmentation-3.0. If unavailable, this no-ops quietly.
"""
from __future__ import annotations

import json
import os
import string
import threading
from pathlib import Path

_pipeline = None
_attempted = False
_lock = threading.Lock()


def _token() -> str | None:
    return os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")


def enabled() -> bool:
    # Opt-in: needs a token AND SHUSH_PYANNOTE_HISTORY=1. Default OFF — live ECAPA
    # speaker counting is the primary path; this batch labeller is optional and
    # depends on a gated HF model.
    return _token() is not None and os.environ.get("SHUSH_PYANNOTE_HISTORY") == "1"


def _get_pipeline():
    global _pipeline, _attempted
    if _attempted:
        return _pipeline
    with _lock:
        if _attempted:
            return _pipeline
        _attempted = True
        tok = _token()
        if not tok:
            print("[history-diar] no HF_TOKEN; pyannote history diarization off.")
            return None
        try:
            import torch
            from pyannote.audio import Pipeline
            # pyannote.audio 4.x uses the "community-1" pipeline by default;
            # 3.x used "speaker-diarization-3.1". Configurable for either.
            model = os.environ.get(
                "SHUSH_PYANNOTE_MODEL", "pyannote/speaker-diarization-community-1"
            )
            print(f"[history-diar] loading pyannote pipeline '{model}'...")
            try:
                pipe = Pipeline.from_pretrained(model, token=tok)
            except TypeError:  # older arg name
                pipe = Pipeline.from_pretrained(model, use_auth_token=tok)
            if pipe is None:
                raise RuntimeError(
                    "pipeline is None — did you accept the model terms on HF?"
                )
            # CPU by default to avoid competing with whisper+llama for VRAM.
            dev = os.environ.get("SHUSH_PYANNOTE_DEVICE", "cpu")
            pipe.to(torch.device(dev))
            _pipeline = pipe
            print(f"[history-diar] pyannote ready on {dev}.")
        except Exception as exc:  # noqa: BLE001
            _pipeline = None
            print(f"[history-diar] disabled: {exc}")
    return _pipeline


def _label(idx: int) -> str:
    # 0->A, 1->B, ... 25->Z, 26->AA
    letters = string.ascii_uppercase
    if idx < 26:
        return letters[idx]
    return letters[idx // 26 - 1] + letters[idx % 26]


def diarize_session(session_dir: Path) -> None:
    """Diarize one finished session. Writes diarization.json and adds speaker
    labels to transcript.jsonl. Safe to call in a background thread."""
    pipe = _get_pipeline()
    if pipe is None:
        return
    wav = session_dir / "audio.wav"
    if not wav.exists():
        return
    try:
        diar = pipe(str(wav))
    except Exception as exc:  # noqa: BLE001
        print(f"[history-diar] failed on {session_dir.name}: {exc}")
        return

    # collect turns and map pyannote's labels (SPEAKER_00...) to A, B, C...
    turns = []
    label_map: dict[str, str] = {}
    for turn, _, spk in diar.itertracks(yield_label=True):
        if spk not in label_map:
            label_map[spk] = _label(len(label_map))
        turns.append({"speaker": label_map[spk], "start": round(turn.start, 2),
                      "end": round(turn.end, 2)})
    turns.sort(key=lambda t: t["start"])
    (session_dir / "diarization.json").write_text(json.dumps(turns, indent=2))

    # tag each transcript line with whichever speaker is talking at its time
    tx_path = session_dir / "transcript.jsonl"
    if tx_path.exists():
        out = []
        for line in tx_path.read_text().splitlines():
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            t = entry.get("t", 0.0)
            spk = next((tu["speaker"] for tu in turns
                        if tu["start"] <= t <= tu["end"]), None)
            if spk is None and turns:  # nearest turn if no exact overlap
                spk = min(turns, key=lambda tu: min(abs(tu["start"] - t),
                                                    abs(tu["end"] - t)))["speaker"]
            entry["speaker"] = spk
            out.append(json.dumps(entry, ensure_ascii=False))
        tx_path.write_text("\n".join(out) + "\n")

    print(f"[history-diar] {session_dir.name}: {len(label_map)} speakers labeled.")


def diarize_session_async(session_dir: Path) -> None:
    if not enabled():
        return
    threading.Thread(
        target=diarize_session, args=(session_dir,), daemon=True,
        name=f"diar-{session_dir.name}",
    ).start()
