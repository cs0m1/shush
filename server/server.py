"""Shush server.

A WebSocket server that the Android app connects to. The phone streams raw
PCM16 mono 16kHz audio as binary frames; the server streams back JSON verdicts.

Two layers, as designed:
  * FAST layer  (numpy, instant): volume + speaker count -> drives the circle.
  * SLOW layer  (whisper + LLM):  transcript + emotional-temperature verdict.

Run:  python -m server.server     (from the shush/ directory)
  or: python server/server.py
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from pathlib import Path

import numpy as np
import websockets

# Support both `python -m server.server` and `python server/server.py`.
try:
    from . import config, crypto, discovery, http_api
    from .pipeline import audio, diarize, diarize_history, judge, recorder, stt
except ImportError:  # run as a loose script
    import os
    import sys

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from server import config, crypto, discovery, http_api
    from server.pipeline import audio, diarize, diarize_history, judge, recorder, stt

RECORD_ROOT = Path(__file__).resolve().parent.parent / config.RECORD_DIR
KEY = crypto.key_from_token(config.TOKEN) if config.ENCRYPTION_ON else b""


class Session:
    """Per-connection state and processing loops."""

    def __init__(self, ws) -> None:
        self.ws = ws
        # recent samples for the instantaneous volume meter (~300ms)
        self.recent = deque(maxlen=int(config.SAMPLE_RATE * 0.3))
        # current utterance being accumulated for phrase-based transcription
        self.utt_buf: list[np.ndarray] = []  # voiced + internal short silences
        self.utt_voiced = 0                  # voiced samples so far
        self.utt_len = 0                     # total samples in utt_buf
        self.trailing_silence = 0            # silence samples since last voice
        self.speakers = SpeakerHolder()
        self.counter = diarize.SpeakerCounter()
        # shared verdict state, updated by the slow loop, broadcast by the fast loop
        self.state = "calm"
        self.trend = "steady"  # easing | steady | rising (from the judge)
        self.reason = ""
        self.last_text = ""    # most recent recognized phrase (for live display)
        # --- per-session settings (the phone can set these at connect) ---
        self.language = config.DEFAULT_LANGUAGE
        self.rel_rise = config.ACOUSTIC_REL_RISE  # acoustic sensitivity
        self.record_enabled = config.RECORD_ENABLED
        self.transcript = deque()  # (ts, text)
        self.last_level = 0.0
        # ~5s of loudness history (at FAST_UPDATE_INTERVAL) for acoustic trajectory
        self.level_hist = deque(maxlen=int(5.0 / config.FAST_UPDATE_INTERVAL))
        # rolling baseline of the speaker's "normal" level (adaptive to mic + person)
        self.level_baseline = config.ACOUSTIC_MIN_LEVEL
        self.alive = True
        self.recorder: recorder.SessionRecorder | None = None

    # --- ingestion ---
    def feed(self, pcm: bytes) -> None:
        samples = audio.pcm16_to_float(pcm)
        if samples.size == 0:
            return
        # create the recorder lazily on first audio, so the phone's record
        # setting (sent right after connect) is already known.
        if self.recorder is None and self.record_enabled:
            self.recorder = recorder.SessionRecorder(RECORD_ROOT)
            print(f"[rec] recording session {self.recorder.session_id}")
        if self.recorder is not None:
            self.recorder.write_audio(samples)
        self.recent.extend(samples.tolist())
        dbfs = audio.rms_dbfs(samples)
        self.last_level = audio.level_0_1(dbfs)
        n = samples.size
        if audio.is_speech(dbfs):
            self.utt_buf.append(samples)
            self.utt_len += n
            self.utt_voiced += n
            self.trailing_silence = 0
        elif self.utt_voiced > 0:
            # keep short internal silences in the buffer so audio stays contiguous;
            # leading silence (before any voice) is dropped.
            self.utt_buf.append(samples)
            self.utt_len += n
            self.trailing_silence += n

    def take_speech(self) -> np.ndarray | None:
        """Pop the current utterance when a phrase ends (a pause) or it gets long."""
        sr = config.SAMPLE_RATE
        if self.utt_voiced < int(config.STT_MIN_UTTERANCE * sr):
            return None
        phrase_ended = self.trailing_silence >= int(config.STT_PHRASE_GAP * sr)
        too_long = self.utt_len >= int(config.STT_MAX_UTTERANCE * sr)
        if not (phrase_ended or too_long):
            return None
        chunk = np.concatenate(self.utt_buf) if self.utt_buf else None
        self.utt_buf = []
        self.utt_voiced = 0
        self.utt_len = 0
        self.trailing_silence = 0
        return chunk

    def rolling_transcript(self) -> str:
        cutoff = time.monotonic() - config.JUDGE_CONTEXT_SECONDS
        while self.transcript and self.transcript[0][0] < cutoff:
            self.transcript.popleft()
        return " ".join(t for _, t in self.transcript).strip()

    def current_level(self) -> float:
        if not self.recent:
            return 0.0
        arr = np.fromiter(self.recent, dtype=np.float32)
        return audio.level_0_1(audio.rms_dbfs(arr))


class SpeakerHolder:
    def __init__(self) -> None:
        self.value = 0


def _apply_control(s: "Session", text: str, peer: str) -> None:
    """Apply a {"type":"config", ...} control message from the phone."""
    try:
        msg = json.loads(text)
    except (ValueError, json.JSONDecodeError):
        return
    if msg.get("type") != "config":
        return
    lang = str(msg.get("language", s.language))
    if lang in config.SUPPORTED_LANGUAGES:
        s.language = lang
    if "sensitivity" in msg:
        try:
            sens = max(0.0, min(1.0, float(msg["sensitivity"])))
            s.rel_rise = round(0.28 - 0.22 * sens, 3)
        except (TypeError, ValueError):
            pass
    if "record" in msg:
        s.record_enabled = bool(msg["record"])
    print(f"[ws] {peer} settings: lang={s.language} "
          f"rel_rise={s.rel_rise} record={s.record_enabled}")


async def _send_verdict(s: "Session", payload: dict) -> None:
    data = json.dumps(payload)
    if config.ENCRYPTION_ON:
        await s.ws.send(crypto.encrypt(KEY, crypto.TYPE_JSON, data.encode()))
    else:
        await s.ws.send(data)


_SEVERITY = {"calm": 0, "tense": 1, "stop": 2}


def _loudness_rising(hist) -> bool:
    """True when loudness is climbing — the pre-escalation build-up. Compares the
    recent second against the few before it."""
    if len(hist) < 20:
        return False
    arr = list(hist)
    recent = sum(arr[-10:]) / 10          # last ~1s
    earlier = sum(arr[-25:-10]) / 15       # the ~1.5s before that
    return recent - earlier > 0.12 and recent > 0.4


def _acoustic_state(level: float, baseline: float, speakers: int, rising: bool,
                    rel_rise: float) -> str:
    """Word-free read of emotional heat, RELATIVE to the speaker's rolling
    baseline — so it adapts to any mic and ignores steady-loud talkers; only a
    rise above one's own norm (or a sharp climb toward it) trips amber.
    rel_rise is the per-session sensitivity (smaller = more sensitive)."""
    if level < config.ACOUSTIC_MIN_LEVEL:
        return "calm"  # essentially quiet
    excess = level - baseline
    if excess >= rel_rise:
        return "tense"  # clearly louder than this person's normal
    if speakers >= 2 and excess >= rel_rise * 0.6:
        return "tense"  # raised + talking over each other
    if rising and excess >= rel_rise * 0.5:
        return "tense"  # predictive: climbing above baseline -> ease up now
    return "calm"


async def fast_loop(s: Session) -> None:
    """Push lightweight signal updates so the circle stays responsive."""
    alpha = config.FAST_UPDATE_INTERVAL / config.ACOUSTIC_BASELINE_TC
    while s.alive:
        try:
            level = s.current_level()
            speakers = s.counter.count()
            s.level_hist.append(level)
            # adapt the baseline only while there's voice, so silence doesn't
            # drag it down; keep it floored at the noise level.
            if level >= config.ACOUSTIC_MIN_LEVEL:
                s.level_baseline += alpha * (level - s.level_baseline)
                s.level_baseline = max(s.level_baseline, config.ACOUSTIC_MIN_LEVEL)
            rising = _loudness_rising(s.level_hist)
            # Show whichever is more severe: the instant acoustic read or the
            # slower word-aware judge. So amber appears the instant you shout
            # (or while you're getting louder), but only the judge raises red.
            acoustic = _acoustic_state(level, s.level_baseline, speakers, rising, s.rel_rise)
            if _SEVERITY[acoustic] >= _SEVERITY.get(s.state, 0):
                broadcast, reason = acoustic, ("voices rising — ease up" if rising and acoustic == "tense" else "")
            else:
                broadcast, reason = s.state, s.reason
            # trend: judge's read, or acoustic rising as an instant override
            trend = "rising" if rising else s.trend
            payload = {
                "type": "signal",
                "level": round(level, 3),
                "speakers": speakers,
                "state": broadcast,
                "trend": trend,
                "reason": reason,
                "text": s.last_text,
            }
            await _send_verdict(s, payload)
        except websockets.ConnectionClosed:
            s.alive = False
            return
        await asyncio.sleep(config.FAST_UPDATE_INTERVAL)


async def slow_loop(s: Session) -> None:
    """Transcribe accumulated speech and run the judge."""
    loop = asyncio.get_running_loop()
    last_judge = 0.0
    while s.alive:
        await asyncio.sleep(0.25)
        chunk = s.take_speech()
        if chunk is not None:
            # update speaker clustering on the whole phrase (heavy work off the
            # event loop), then transcribe it
            await loop.run_in_executor(None, s.counter.observe, chunk)
            if stt.available():
                text = await loop.run_in_executor(None, stt.transcribe, chunk, s.language)
                if text:
                    s.transcript.append((time.monotonic(), text))
                    s.last_text = text
                    if s.recorder is not None:
                        s.recorder.write_line(text, s.state, s.counter.count())

        now = time.monotonic()
        if now - last_judge >= config.JUDGE_INTERVAL:
            last_judge = now
            transcript = s.rolling_transcript()
            level = s.current_level()
            speakers = s.counter.count()
            overlap = speakers >= 2 and level > 0.6
            verdict = await loop.run_in_executor(
                None, judge.judge, transcript, level, overlap, speakers
            )
            s.state = verdict["state"]
            s.trend = verdict.get("trend", "steady")
            s.reason = verdict["reason"]


async def handle(ws) -> None:
    peer = getattr(ws, "remote_address", ("?",))[0]
    print(f"[ws] client connected: {peer}")
    s = Session(ws)  # recorder is created lazily on first audio (honours settings)
    tasks = [asyncio.create_task(fast_loop(s)), asyncio.create_task(slow_loop(s))]
    try:
        async for message in ws:
            if config.ENCRYPTION_ON:
                if not isinstance(message, bytes):
                    continue  # encrypted mode: everything is binary
                try:
                    mtype, payload = crypto.decrypt(KEY, message)
                except Exception:  # noqa: BLE001 - bad/absent token
                    print(f"[ws] {peer} auth/decrypt failed — wrong token? closing")
                    break
                if mtype == crypto.TYPE_AUDIO:
                    s.feed(payload)
                elif mtype == crypto.TYPE_JSON:
                    _apply_control(s, payload.decode("utf-8", "ignore"), peer)
            else:
                if isinstance(message, bytes):
                    s.feed(message)
                else:
                    _apply_control(s, message, peer)
    except websockets.ConnectionClosed:
        pass
    finally:
        s.alive = False
        for t in tasks:
            t.cancel()
        if s.recorder is not None:
            s.recorder.close()
            recorder.write_sessions_index(RECORD_ROOT)
            print(f"[rec] saved session {s.recorder.session_id}")
            # accurate post-session diarization (pyannote), if a token is set
            diarize_history.diarize_session_async(s.recorder.dir)
        print(f"[ws] client disconnected: {peer}")


async def main() -> None:
    if config.RECORD_ENABLED:
        recorder.write_sessions_index(RECORD_ROOT)  # ensure sessions.json exists
        http_api.start(RECORD_ROOT)
    print("=" * 56)
    print(" Shush server")
    print(f"  listening : ws://{config.HOST}:{config.PORT}  (live audio)")
    if config.RECORD_ENABLED:
        print(f"  history   : http://{config.HOST}:{config.HTTP_PORT}  -> {RECORD_ROOT}")
    print(f"  STT       : {stt.status()}")
    print(f"  speakers  : {diarize.status()}")
    print(f"  judge     : ollama {config.OLLAMA_MODEL} "
          f"({'reachable' if judge.available() else 'NOT reachable'})")
    print(f"  history   : pyannote diarization "
          f"{'ON' if diarize_history.enabled() else 'off (live ECAPA counting is primary)'}")
    if config.ENCRYPTION_ON:
        print("  security  : AES-256-GCM encrypted + token-authenticated")
        print(f"  TOKEN     : {config.TOKEN}   <- enter this in the phone (gear → token)")
    else:
        print("  security  : OFF (plaintext) — set SHUSH_TOKEN to enable")
    print("  tip: phone finds the server automatically; just enter the token.")
    print("=" * 56)
    loop = asyncio.get_running_loop()
    # advertise on the LAN (zeroconf's sync API must run off the asyncio loop)
    await loop.run_in_executor(None, discovery.register)
    if stt.available():
        print("[stt] warming up GPU kernels…")
        await loop.run_in_executor(None, stt.warmup)
        print("[stt] warm. live transcription ready.")
    print("[diarize] warming up speaker embeddings…")
    await loop.run_in_executor(None, diarize.warmup)
    if judge.available():
        print("[judge] warming up model in VRAM…")
        await loop.run_in_executor(None, judge.warmup)
        print("[judge] warm. verdicts ready.")
    async with websockets.serve(handle, config.HOST, config.PORT, max_size=None):
        await asyncio.Future()  # run forever


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nbye")
