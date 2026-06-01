"""Laptop-mic test client.

Streams your laptop microphone to the Shush server exactly like the phone will,
and prints the verdicts it gets back. Lets you test the whole brain before the
Android app is built.

Setup:  pip install sounddevice websockets numpy
Run:    python tools/mic_client.py            # connects to localhost
        python tools/mic_client.py ws://10.1.1.233:8765
"""
from __future__ import annotations

import asyncio
import json
import sys

import numpy as np
import sounddevice as sd
import websockets

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8765"
SAMPLE_RATE = 16_000
BLOCK = 1600  # 100ms


async def main() -> None:
    loop = asyncio.get_running_loop()
    q: asyncio.Queue[bytes] = asyncio.Queue()

    def on_audio(indata, frames, time_info, status):  # called from audio thread
        pcm = (np.clip(indata[:, 0], -1, 1) * 32767).astype("<i2").tobytes()
        loop.call_soon_threadsafe(q.put_nowait, pcm)

    print(f"connecting to {URL} ...")
    async with websockets.connect(URL, max_size=None) as ws:
        print("connected. speak into the mic (Ctrl+C to quit).\n")

        async def sender():
            while True:
                await ws.send(await q.get())

        async def receiver():
            async for msg in ws:
                d = json.loads(msg)
                bar = "#" * int(d.get("level", 0) * 30)
                line = (f"\r[{d.get('state','?'):5}] spk={d.get('speakers',0)} "
                        f"|{bar:<30}| {d.get('reason','')[:40]}")
                print(line, end="", flush=True)

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                            blocksize=BLOCK, dtype="float32", callback=on_audio):
            await asyncio.gather(sender(), receiver())


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nbye")
