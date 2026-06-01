"""Cheap, instant audio features: volume + voice activity.

This is the "fast layer". No ML, just numpy. It keeps the circle on the phone
feeling alive in real time, independent of the slower STT/judge layers.
"""
from __future__ import annotations

import math

import numpy as np

from .. import config


def pcm16_to_float(data: bytes) -> np.ndarray:
    """Decode little-endian PCM16 bytes into a float32 array in [-1, 1]."""
    if not data:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(data, dtype="<i2").astype(np.float32)
    return samples / 32768.0


def rms_dbfs(samples: np.ndarray) -> float:
    """Root-mean-square level of a float signal, in dBFS (<= 0)."""
    if samples.size == 0:
        return config.DBFS_FLOOR
    rms = float(np.sqrt(np.mean(np.square(samples))))
    if rms <= 1e-9:
        return config.DBFS_FLOOR
    return 20.0 * math.log10(rms)


def level_0_1(dbfs: float) -> float:
    """Map a dBFS value onto 0..1 for the UI circle, clamped."""
    span = config.DBFS_CEIL - config.DBFS_FLOOR
    x = (dbfs - config.DBFS_FLOOR) / span
    return max(0.0, min(1.0, x))


def is_speech(dbfs: float) -> bool:
    """Dead-simple energy-gate VAD. Good enough to drive the slow layer."""
    return dbfs >= config.VAD_DBFS_THRESHOLD
