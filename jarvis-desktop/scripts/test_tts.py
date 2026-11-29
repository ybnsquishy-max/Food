"""Speak a test line through ElevenLabs.

    python scripts/test_tts.py
    python scripts/test_tts.py "Any words you like"
    python scripts/test_tts.py --save hello.wav     (write a WAV file instead of playing it)
"""
import argparse
import time
import wave

from _common import settings
from tts import Speaker, TTSError

ap = argparse.ArgumentParser()
ap.add_argument("text", nargs="?", default="Hello, I'm Jarvis. If you can hear this, my voice is working perfectly.")
ap.add_argument("--save", metavar="FILE.wav", help="save the audio to a file instead of playing it")
args = ap.parse_args()
s = settings()


class WavPlayer:
    def __init__(self):
        self.w = wave.open(args.save, "wb"); self.w.setnchannels(1); self.w.setsampwidth(2); self.w.setframerate(s.tts_sample_rate)
    def write(self, pcm): self.w.writeframes(pcm)
    def finish(self): self.w.close()
    abort = finish


speaker = Speaker(s.elevenlabs_api_key, s.voice_id, s.tts_model, s.tts_sample_rate, s.speaker_device,
                  s.elevenlabs_base_url, player_factory=WavPlayer if args.save else None)
print(f"Voice {s.voice_id}, model {s.tts_model}")
t0 = time.perf_counter()
first = []
try:
    speaker.say(args.text, on_first_audio=lambda: first.append(time.perf_counter()))
except TTSError as exc:
    print(f"FAILED: {exc}")
    raise SystemExit(1)
print(f"OK. First audio after {first[0] - t0:.2f}s, finished after {time.perf_counter() - t0:.2f}s."
      + (f" Saved to {args.save}." if args.save else ""))
