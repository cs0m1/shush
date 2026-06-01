"""The judge: a small local LLM (via Ollama) that reads the rolling transcript
plus cheap signals and decides the conversation's emotional temperature.

Output verdict states:
  "calm"  -> green/blue, all good
  "tense" -> amber, things are heating up
  "stop"  -> red, take a breath; you may be about to say something you regret

Fully local. Nothing leaves the laptop.
"""
from __future__ import annotations

import json

import requests

from .. import config

SYSTEM_PROMPT = """You are a calm, careful conversation-safety monitor whose job
is EARLY WARNING — catching escalation before someone says something hurtful
they'll regret, not after.

You receive a rolling transcript of a live spoken conversation plus signals
(average loudness 0-1, whether people are talking over each other, number of
speakers). Judge the emotional TRAJECTORY, not the topic.

Conflict escalates through a recognizable arc before a blowup:
complaint -> criticism -> defensiveness -> contempt/sarcasm -> personal attacks.
Watch for that arc forming and warn on the way UP.

Return STRICT JSON only, no prose, with this shape:
{"state": "calm|tense|stop", "trend": "easing|steady|rising", "reason": "<max 8 words>"}

state:
- "calm": normal conversation, even if loud or excited/joking.
- "tense": the escalation arc is forming — criticism, defensiveness, contempt,
  raised voices with anger, interrupting. Flag this EARLY, as it starts.
- "stop": a hurtful line is imminent or beginning (insult, threat, contempt,
  personal attack). The "say-something-you'll-regret" moment.

trend: where it's heading over the last few lines — getting worse ("rising"),
holding ("steady"), or cooling down ("easing").

Be conservative with "stop" (only when genuinely warranted), but be willing to
warn EARLY with "tense" + "rising" so the person can tone it down in time.
Reason must be short, specific, and non-judgmental (e.g. "criticism turning
personal", "voices rising fast")."""


def _fallback_verdict(loudness: float, overlap: bool) -> dict:
    """Heuristic used when the LLM is unreachable, so the app still reacts."""
    if loudness > 0.85 and overlap:
        return {"state": "tense", "trend": "rising", "reason": "loud + talking over"}
    if loudness > 0.7:
        return {"state": "tense", "trend": "steady", "reason": "raised voices"}
    return {"state": "calm", "trend": "steady", "reason": ""}


def available() -> bool:
    try:
        r = requests.get(f"{config.OLLAMA_URL}/api/tags", timeout=1.5)
        return r.ok
    except requests.RequestException:
        return False


def warmup() -> None:
    """Load the model into VRAM now so the first live verdict isn't a ~6s wait."""
    if not available():
        return
    judge("warmup hello there how are you", 0.3, False, 1)


def judge(transcript: str, loudness: float, overlap: bool, speakers: int) -> dict:
    """Return {'state', 'reason'}. Never raises."""
    if not transcript.strip():
        return _fallback_verdict(loudness, overlap)

    user = (
        f"signals: loudness={loudness:.2f}, talking_over={overlap}, "
        f"speakers={speakers}\n\ntranscript:\n{transcript}"
    )
    try:
        r = requests.post(
            f"{config.OLLAMA_URL}/api/chat",
            json={
                "model": config.OLLAMA_MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user},
                ],
                "format": "json",
                "stream": False,
                "keep_alive": "30m",  # keep the model pinned in VRAM between passes
                "options": {"temperature": 0.2},
            },
            timeout=20,
        )
        r.raise_for_status()
        content = r.json()["message"]["content"]
        data = json.loads(content)
        state = str(data.get("state", "calm")).lower()
        if state not in ("calm", "tense", "stop"):
            state = "calm"
        trend = str(data.get("trend", "steady")).lower()
        if trend not in ("easing", "steady", "rising"):
            trend = "steady"
        reason = str(data.get("reason", ""))[:80]
        return {"state": state, "trend": trend, "reason": reason}
    except (requests.RequestException, KeyError, json.JSONDecodeError) as exc:
        print(f"[judge] LLM unavailable, using fallback: {exc}")
        return _fallback_verdict(loudness, overlap)
