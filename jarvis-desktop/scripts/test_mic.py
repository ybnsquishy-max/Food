"""Check your microphone.

    python scripts/test_mic.py           show a live level meter for 5 seconds
    python scripts/test_mic.py --list    list audio devices (use the number for MIC_DEVICE / SPEAKER_DEVICE)
"""
import argparse
import time

import numpy as np

from _common import settings

ap = argparse.ArgumentParser()
ap.add_argument("--list", action="store_true")
ap.add_argument("--seconds", type=float, default=5)
args = ap.parse_args()

try:
    import sounddevice as sd
except OSError as exc:
    print(f"The audio library couldn't load: {exc}\nSee README → Troubleshooting → PortAudio.")
    raise SystemExit(1)

if args.list:
    print(sd.query_devices())
    print("\n> = default input, < = default output")
    raise SystemExit(0)

s = settings(need_voice=False)
from audio_in import EnergyVAD, MicError, Recorder  # noqa: E402

r = Recorder(s.sample_rate, s.mic_device)
try:
    r.open()
except MicError as exc:
    print(f"Microphone problem: {exc}")
    raise SystemExit(1)
print(f"Say something for {args.seconds:g} seconds…")
r.begin()
vad, end = EnergyVAD(), time.time() + args.seconds
while time.time() < end:
    time.sleep(0.1)
    frames = list(r._q.queue)[-3:]
    if frames:
        f = np.concatenate(frames)
        level = float(np.sqrt(np.mean(f.astype(np.float32) ** 2)))
        bar = "#" * min(50, int(level / 100))
        print(f"\r{'speech ' if vad.is_speech(f) else 'quiet  '} {bar:<50}", end="", flush=True)
rec = r.end(); r.close()
print(f"\nHeard about {rec.speech_ms / 1000:.1f}s of speech. " + ("Mic works!" if rec.has_speech else "That's very quiet: check the mic and its permission."))
