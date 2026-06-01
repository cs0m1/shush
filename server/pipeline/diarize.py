"""Live speaker counting.

Primary path: real speaker embeddings (SpeechBrain ECAPA-TDNN). Each ~1s of
voiced audio is embedded into a 192-d voice fingerprint; fingerprints are
clustered online by cosine similarity, so distinct voices form distinct
clusters. This is far more accurate than pitch and is what drives the live
speaker dots.

Fallback path: if torch/speechbrain aren't importable, a crude pitch-clustering
heuristic keeps the dots working (just less accurate).

For accurate *post-session* diarization (history view), see diarize_history.py
(pyannote, batch).
"""
from __future__ import annotations

import threading
import time

import numpy as np

from .. import config

# ---------------------------------------------------------------------------
# Embedding model (lazy, shared)
# ---------------------------------------------------------------------------
_embed_model = None
_embed_attempted = False
_embed_lock = threading.Lock()


def _get_embed_model():
    global _embed_model, _embed_attempted
    if _embed_attempted:
        return _embed_model
    with _embed_lock:
        if _embed_attempted:
            return _embed_model
        _embed_attempted = True
        try:
            from speechbrain.inference.speaker import EncoderClassifier
            # Default CPU: keeps it off the GPU (avoids a cuDNN version clash with
            # ctranslate2's CUDA-12 libs on LD_LIBRARY_PATH) and it's plenty fast
            # for a per-phrase embedding (~tens of ms).
            import os
            device = os.environ.get("SHUSH_DIARIZE_DEVICE", "cpu")
            print(f"[diarize] loading ECAPA speaker embeddings on {device}...")
            _embed_model = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                run_opts={"device": device},
            )
            print("[diarize] embeddings ready.")
        except Exception as exc:  # noqa: BLE001
            _embed_model = None
            print(f"[diarize] embeddings unavailable, using pitch fallback: {exc}")
    return _embed_model


def _embed(samples: np.ndarray):
    model = _get_embed_model()
    if model is None:
        return None
    try:
        import torch
        with torch.no_grad():
            wav = torch.tensor(samples, dtype=torch.float32).unsqueeze(0)
            emb = model.encode_batch(wav).squeeze().detach().cpu().numpy()
        norm = np.linalg.norm(emb)
        return emb / norm if norm > 0 else None
    except Exception as exc:  # noqa: BLE001
        print(f"[diarize] embed error: {exc}")
        return None


# ---------------------------------------------------------------------------
# Online clustering counters
# ---------------------------------------------------------------------------
class _EmbeddingCounter:
    """Counts distinct voices by clustering ECAPA embeddings online.

    observe() is called once per transcribed *phrase* (from the slow loop, in an
    executor), so the heavy embedding never blocks the audio/event loop.
    """

    MEMORY_SECONDS = 20.0

    def __init__(self) -> None:
        # each cluster: {"centroid": np.ndarray, "n": int, "last": ts}
        self._clusters: list[dict] = []

    def observe(self, samples: np.ndarray) -> None:
        if samples.size < int(config.DIARIZE_MIN_PHRASE_SEC * config.SAMPLE_RATE):
            return  # too short to embed reliably
        emb = _embed(samples)
        if emb is None:
            return
        now = time.monotonic()
        best, best_sim = None, -1.0
        for c in self._clusters:
            sim = float(np.dot(emb, c["centroid"]))  # both unit-norm -> cosine
            if sim > best_sim:
                best_sim, best = sim, c
        if best is not None and best_sim >= config.DIARIZE_SIM_THRESHOLD:
            n = best["n"] + 1
            best["centroid"] = best["centroid"] * (best["n"] / n) + emb / n
            best["centroid"] /= max(np.linalg.norm(best["centroid"]), 1e-9)
            best["n"] = n
            best["last"] = now
        else:
            self._clusters.append({"centroid": emb, "n": 1, "last": now})

    def count(self) -> int:
        now = time.monotonic()
        self._clusters = [c for c in self._clusters if now - c["last"] <= self.MEMORY_SECONDS]
        # only count voices confirmed by recurrence; this kills spurious one-off
        # clusters that otherwise inflate the speaker count.
        confirmed = sum(1 for c in self._clusters if c["n"] >= config.DIARIZE_MIN_OBS)
        if confirmed == 0:
            return 1 if self._clusters else 0  # someone's talking, just unconfirmed
        return confirmed


# --- pitch fallback (no torch needed) ---
def estimate_pitch_hz(samples: np.ndarray) -> float | None:
    if samples.size < config.SAMPLE_RATE // 20:
        return None
    x = samples - np.mean(samples)
    if np.max(np.abs(x)) < 1e-3:
        return None
    corr = np.correlate(x, x, mode="full")[x.size - 1:]
    min_lag = config.SAMPLE_RATE // 400
    max_lag = config.SAMPLE_RATE // 70
    if max_lag >= corr.size:
        return None
    segment = corr[min_lag:max_lag]
    if segment.size == 0:
        return None
    peak = int(np.argmax(segment)) + min_lag
    if corr[peak] <= 0:
        return None
    return config.SAMPLE_RATE / peak


class _PitchCounter:
    CLUSTER_TOLERANCE_HZ = 45.0
    MEMORY_SECONDS = 20.0

    def __init__(self) -> None:
        self._clusters: list[list[float]] = []

    def observe(self, samples: np.ndarray) -> None:
        pitch = estimate_pitch_hz(samples)
        if pitch is None:
            return
        now = time.monotonic()
        best, best_d = None, self.CLUSTER_TOLERANCE_HZ
        for c in self._clusters:
            d = abs(c[0] - pitch)
            if d < best_d:
                best_d, best = d, c
        if best is None:
            self._clusters.append([pitch, now])
        else:
            best[0] = 0.8 * best[0] + 0.2 * pitch
            best[1] = now

    def count(self) -> int:
        now = time.monotonic()
        self._clusters = [c for c in self._clusters if now - c[1] <= self.MEMORY_SECONDS]
        return max(1, len(self._clusters)) if self._clusters else 0


def SpeakerCounter():
    """Factory: real embedding counter if available, else pitch heuristic."""
    if _get_embed_model() is not None:
        return _EmbeddingCounter()
    return _PitchCounter()


def status() -> str:
    return "ecapa embeddings" if _get_embed_model() is not None else "pitch heuristic (fallback)"


def warmup() -> None:
    """Load + JIT the embedding model now so the first speaker read is fast."""
    if _get_embed_model() is not None:
        _embed(np.zeros(int(config.SAMPLE_RATE * 1.0), dtype=np.float32))
