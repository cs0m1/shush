<p align="center"><img src="assets/logo.svg" width="120" alt="Shush logo"></p>

# Shush 🤫

A minimalist "conversation mood ring." Your phone is a dumb mic + a breathing
circle; your laptop does all the thinking. In a heated conversation the circle
goes **calm → tense → stop (red)** so you can catch yourself before saying
something you'll regret.

Everything runs **locally**. Audio goes phone → your laptop over your WiFi; the
transcript is judged by a local LLM via Ollama. Nothing leaves your machine.

## Quick start

### Server — Docker (easiest, with GPU)
Needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) for GPU passthrough.
```bash
git clone <this-repo> && cd shush
docker compose up --build      # starts Shush + Ollama, both on the GPU
docker compose exec ollama ollama pull llama3.2:3b   # one-time: the judge model
```
The server prints a **TOKEN** in the logs (and advertises itself on your WiFi).

### Server — bare metal (no Docker)
```bash
./setup_server.sh          # venv + deps; auto-detects GPU vs CPU
ollama serve & ollama pull llama3.2:3b
./run_server.sh            # prints the TOKEN + advertises on your WiFi
```

### App
- **Easiest:** download `app-debug.apk` from **GitHub Actions → CI → Artifacts**
  (built on every push — no toolchain needed) and install it.
- **Or:** `cd android && ./gradlew assembleDebug`, or use `./install_app.sh` (adb).

Open the app on the **same WiFi**: it **finds your laptop automatically** (mDNS)
**and auto-pairs** — the first device to connect grabs the security token by
itself, then pairing locks. No IP, no typing. Pick your language on first run;
tap the **gear** for settings (language, sensitivity, recording, token).

## Security
The live stream (audio **and** the returned transcript/verdicts) is
**AES-256-GCM encrypted** with a key derived from the server token, and the
recordings HTTP port requires that token — so a Wi-Fi sniffer can't listen in
and only your paired phone can connect. Pairing is **trust-on-first-use**: safe
on your own network at setup. To pair a second device, re-open pairing with
`SHUSH_REPAIR=1` (or delete `.shush_paired`). To run without encryption, set
`SHUSH_ENCRYPTION=0`.

Languages: **English, Hungarian, Estonian**.

```
PHONE (Kotlin/Compose)            LAPTOP (Python)
┌────────────────┐  PCM audio    ┌─────────────────────────────────┐
│ mic + circle   │ ──WebSocket──►│ volume/VAD  ──► circle level     │
│   (live)       │   :8765       │ pitch count ──► speaker dots     │
│  verdict JSON  │ ◄─────────────│ whisper STT ─┐                   │
│                │               │ ollama judge ┴► state + reason   │
│                │               │ recorder ────► recordings/<id>/  │
│ history screen │  HTTP :8766   │   audio.wav + transcript.jsonl   │
│  + playback    │ ◄─────────────│ static file server               │
└────────────────┘               └─────────────────────────────────┘
```

Two ports: **8765** carries live audio + verdicts (WebSocket); **8766** serves
past recordings + transcripts for the History screen (HTTP).

## Two layers (so the circle never lags)
- **Fast layer** (numpy, instant): loudness + speaker count + loudness
  *trajectory* → the circle is always alive and responsive (~100 ms).
- **Slow layer** (Whisper + LLM, ~1–2s): transcript + emotional-temperature
  verdict → the red "stop."

## Predictive early warning ("ease up *before* you say it")
Shush doesn't only react to what was said — it watches the *trajectory*. Two
predictive signals:
- **Acoustic:** when loudness is *climbing* (not just already loud), the circle
  goes amber and pulses with reason "voices rising — ease up" — within ~100 ms,
  no words needed. Catches the build-up.
- **Verbal:** the judge LLM is prompted to read the escalation arc (complaint →
  criticism → defensiveness → contempt → attack) and flag `tense` *as the
  pattern forms*, with a `trend` of easing / steady / **rising**, reserving the
  red `stop` for the imminent-blowup moment.

The phone shows this as the ring **throbbing** while `trend == "rising"`. You
can't predict the exact words — but the *direction* is very predictable, and
that's the window to tone it down.

---

## 1. Laptop server

```bash
cd shush
python3 -m venv .venv && source .venv/bin/activate
pip install -r server/requirements.txt        # core: websockets, numpy, requests
./run_server.sh                                # starts ws://0.0.0.0:8765 (GPU-ready)
```

It runs immediately with **volume + speaker count** working. Transcription and
the smart judge turn on once you add the two optional pieces below.

### Add speech-to-text (Whisper) — GPU
```bash
pip install faster-whisper
# CUDA-12 runtime libs so ctranslate2 can use the GPU (driver supporting CUDA
# 12 or newer is enough — CUDA is backward compatible):
pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```
Then **always launch with `./run_server.sh`** instead of calling python directly
— it puts the venv's CUDA libs on `LD_LIBRARY_PATH` and warms up the GPU so the
first transcription is fast (~30 ms/window warm, vs a one-time ~6 s JIT).
> Without the cu12 libs the model loads on GPU but inference throws
> `libcublas.so.12 not found`. Set `SHUSH_WHISPER_DEVICE=cpu` to force CPU.
> On Python 3.14 the wheels do exist (ctranslate2 ≥4.7).

### Latency (measured on an RTX 5060)
- Circle / volume / speaker dots: **~100 ms** (fast layer, real-time).
- Transcript text: **~1.5 s** (the STT window) + ~30 ms compute.
- Smart "stop" verdict: **~2–3 s** (window + ~0.9 s for the llama3.2:3b judge).
Tunables in `config.py`: `STT_WINDOW_SECONDS`, `JUDGE_INTERVAL`.

### Add the judge (Ollama)
```bash
ollama serve            # if not already running
ollama pull llama3.2:3b # small + fast; good first choice
```
The server auto-detects Ollama at `http://localhost:11434`. Until then it falls
back to a loudness heuristic for the verdict.

### Test the whole brain from the laptop (no phone needed)
```bash
pip install sounddevice
python tools/mic_client.py        # streams your laptop mic, prints verdicts
```

---

## 2. Android app

You don't have the Android SDK yet — install **Android Studio** (it bundles the
SDK), then:

1. Open `shush/android/` in Android Studio. It will generate the Gradle wrapper
   and sync (downloads Gradle 8.9 + dependencies on first run).
   - CLI alternative if you have `gradle` installed: `cd android && gradle wrapper`
     then `./gradlew installDebug`.
2. Plug in your phone (USB debugging on) and hit **Run**.
3. In the app, set the address to **`ws://10.1.1.233:8765`** (your laptop's LAN
   IP — re-check with `hostname -I` if it changes) and tap **listen**.

Phone and laptop must be on the **same WiFi**. Cleartext `ws://` to private IPs
is already allowed via the network-security config.

---

## Config
All tunables live in `server/config.py` (or env vars): ports, Whisper model,
`SHUSH_OLLAMA_MODEL`, VAD threshold, the dBFS→circle mapping, judge interval.

## History / playback
Every live session is recorded on the laptop to `recordings/<timestamp>/`
(`audio.wav` + `transcript.jsonl` + `meta.json`). Tap **history** (top-right on
the live screen) to browse past sessions, read the transcript, and play the
stored audio back — tapping a transcript line seeks the audio to that moment.
State-colored dots mark where things were calm / tense / stop.

Recording is on by default; disable with `SHUSH_RECORD=0`.

> ⚠️ Storing recordings of other people has real consent/legal implications
> (recording-consent laws vary by region). This is a personal tool — be mindful
> of who you record and tell people they're being recorded.

## What's real vs. stubbed
- ✅ End-to-end audio streaming, volume → circle, two-layer verdict flow.
- ✅ Local LLM judge with a conservative "stop only when warranted" prompt.
- ✅ Session recording + transcript log + in-app playback (seek by transcript line).
- 🟡 **Speaker counting** is a crude pitch-clustering heuristic. For real
  diarization swap `pipeline/diarize.py` for `pyannote.audio` (needs torch + a
  HuggingFace token) behind the same `SpeakerCounter.observe()` interface.
```
