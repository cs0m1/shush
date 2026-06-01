"""Speech-to-text via faster-whisper.

Designed to degrade gracefully: if the model/library can't load (e.g. no
wheels for this Python version, no GPU, model not downloaded yet), the rest of
the pipeline keeps running with transcription simply disabled. The circle,
speaker count and volume layers don't depend on this.
"""
from __future__ import annotations

import threading

import numpy as np

from .. import config

_model = None
_load_attempted = False
_load_error: str | None = None
_lock = threading.Lock()


def _ensure_model():
    """Lazily load the Whisper model once. Returns the model or None."""
    global _model, _load_attempted, _load_error
    if _load_attempted:
        return _model
    with _lock:
        if _load_attempted:
            return _model
        _load_attempted = True
        try:
            from faster_whisper import WhisperModel  # heavy import, lazy
        except Exception as exc:  # noqa: BLE001
            _load_error = str(exc)
            _model = None
            print(f"[stt] DISABLED (faster-whisper not importable): {exc}")
            return _model

        # Resolve the device. "auto" (and "cuda") try the GPU first, then fall
        # back to CPU so transcription works on any machine — GPU or not.
        if config.WHISPER_DEVICE == "cpu":
            attempts = [("cpu", "int8")]
        else:  # "auto" or "cuda"
            attempts = [("cuda", config.WHISPER_COMPUTE), ("cpu", "int8")]
        for device, compute in attempts:
            try:
                print(f"[stt] loading faster-whisper '{config.WHISPER_MODEL}' "
                      f"on {device} ({compute})...")
                _model = WhisperModel(
                    config.WHISPER_MODEL, device=device, compute_type=compute,
                )
                print(f"[stt] model ready on {device}.")
                return _model
            except Exception as exc:  # noqa: BLE001
                _load_error = str(exc)
                print(f"[stt] load on {device} failed: {exc}")
        _model = None
        print("[stt] DISABLED (no working device).")
    return _model


def available() -> bool:
    return _ensure_model() is not None


def warmup() -> None:
    """Run one throwaway inference so the first *real* transcription is fast.
    The very first CUDA call JIT-compiles kernels (~6s); doing it here at
    startup keeps live latency at the warm ~30ms/window."""
    if _ensure_model() is None:
        return
    import numpy as np
    transcribe(np.zeros(config.SAMPLE_RATE, dtype=np.float32))  # 1s of silence


def status() -> str:
    if available():
        return f"ok ({config.WHISPER_MODEL})"
    return f"disabled: {_load_error or 'not loaded'}"


def transcribe(samples: np.ndarray, language: str = "en") -> str:
    """Transcribe a float32 mono 16kHz chunk in the given language.
    Returns '' if STT is unavailable."""
    model = _ensure_model()
    if model is None or samples.size == 0:
        return ""
    try:
        segments, _info = model.transcribe(
            samples,
            language=language or None,  # None -> Whisper auto-detects
            vad_filter=True,
            beam_size=1,  # fast
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
    except Exception as exc:  # noqa: BLE001
        print(f"[stt] transcribe error: {exc}")
        return ""
