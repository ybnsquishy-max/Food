"""Transcribe a recording with Groq Whisper.

    python scripts/test_stt.py                 record 5 seconds from the mic, then transcribe
    python scripts/test_stt.py sample.wav      transcribe a 16-bit WAV file
    python scripts/test_stt.py --seconds 8

Tip: `python scripts/test_tts.py --save sample.wav` makes a sample to try.
"""
import argparse
import time

import groq

from _common import settings
from audio_in import MicError, Recorder, Recording
from models import ModelError, available_models, choose
from stt import STTError, Transcriber

ap = argparse.ArgumentParser()
ap.add_argument("wav", nargs="?")
ap.add_argument("--seconds", type=float, default=5)
args = ap.parse_args()
s = settings(need_voice=False)

client = groq.Groq(api_key=s.groq_api_key, base_url=s.groq_base_url, max_retries=1)
try:
    model = choose(available_models(client), s.stt_model, s.llm_model).stt
except ModelError as exc:
    print(f"FAILED: {exc}")
    raise SystemExit(1)

if args.wav:
    rec = Recording.from_wav(args.wav)
else:
    r = Recorder(s.sample_rate, s.mic_device)
    try:
        r.open()
    except MicError as exc:
        print(f"Microphone problem: {exc}")
        raise SystemExit(1)
    input(f"Press Enter, then talk for {args.seconds:g} seconds…")
    r.begin(); time.sleep(args.seconds); rec = r.end(); r.close()
print(f"{rec.duration_ms / 1000:.1f}s of audio, about {rec.speech_ms / 1000:.1f}s of it speech. Sending to {model}…")
t0 = time.perf_counter()
try:
    text = Transcriber(client, model, s.language).transcribe(rec)
except STTError as exc:
    print(f"FAILED: {exc}")
    raise SystemExit(1)
print(f"OK ({time.perf_counter() - t0:.2f}s): {text!r}")
