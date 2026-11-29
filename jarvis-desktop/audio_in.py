"""Microphone input: recording, simple voice-activity detection, and the ways you tell Jarvis to listen.

How you start/stop talking is a "trigger". Today there are two:
  EnterTrigger    press Enter to start, Enter to stop (works everywhere, no permissions)
  HoldKeyTrigger  hold a key (default space) while you talk
A future WakeWordTrigger ("Hey Jarvis") would wait for the phrase and then use
Recorder.record_until_silence(), with no changes to the rest of the app.
"""
from __future__ import annotations

import collections
import io
import queue
import threading
import time
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np

FRAME_MS = 30


class MicError(Exception):
    """No usable microphone (none plugged in, permission denied, or the device is busy)."""


# ------------------------------------------------------------------------------------------
# Recordings and voice activity detection
# ------------------------------------------------------------------------------------------

@dataclass
class Recording:
    samples: np.ndarray          # int16 mono
    sample_rate: int
    speech_ms: int               # how much of it sounded like speech

    @property
    def duration_ms(self) -> int:
        return int(len(self.samples) * 1000 / self.sample_rate)

    @property
    def has_speech(self) -> bool:
        return self.speech_ms >= 250

    def to_wav_bytes(self) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.sample_rate)
            w.writeframes(self.samples.astype(np.int16).tobytes())
        return buf.getvalue()

    @classmethod
    def from_wav(cls, path_or_bytes) -> "Recording":
        src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
        with wave.open(src, "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError("WAV must be 16-bit PCM")
            data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
            if w.getnchannels() > 1:
                data = data.reshape(-1, w.getnchannels())[:, 0]
            rate = w.getframerate()
        vad = EnergyVAD()
        n = int(rate * FRAME_MS / 1000)
        speech = sum(FRAME_MS for i in range(0, len(data) - n + 1, n) if vad.is_speech(data[i:i + n]))
        return cls(data.copy(), rate, speech)


class EnergyVAD:
    """Very simple voice detector: a frame is speech if it's clearly louder than the background.

    The background level adapts slowly, so a humming fan or air conditioner doesn't count as talking.
    """

    def __init__(self, min_rms: float = 350.0, ratio: float = 3.0) -> None:
        self.noise = 120.0
        self.min_rms = min_rms
        self.ratio = ratio

    def is_speech(self, frame: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2))) if len(frame) else 0.0
        speech = rms > max(self.min_rms, self.noise * self.ratio)
        if not speech:
            self.noise = 0.95 * self.noise + 0.05 * rms
        return speech


# ------------------------------------------------------------------------------------------
# Recorder
# ------------------------------------------------------------------------------------------

class Recorder:
    """Keeps the microphone open and hands out recordings.

    The mic stays open between turns so the start of your first word isn't clipped (opening an
    audio device takes a moment). The last ~0.3 s before you press the key is included too.
    """

    def __init__(self, sample_rate: int = 16000, device: int | str | None = None, preroll_ms: int = 300) -> None:
        self.sample_rate = sample_rate
        self.device = device
        self.frame_len = int(sample_rate * FRAME_MS / 1000)
        self._preroll: collections.deque = collections.deque(maxlen=max(1, preroll_ms // FRAME_MS))
        self._q: queue.Queue = queue.Queue()
        self._capturing = False
        self._lock = threading.Lock()
        self._stream = None

    # -- device ------------------------------------------------------------------------------
    def open(self) -> None:
        try:
            import sounddevice as sd
        except OSError as exc:  # PortAudio library missing (mostly Linux)
            raise MicError(f"The audio library couldn't load ({exc}). See README: PortAudio.") from exc
        try:
            sd.check_input_settings(device=self.device, channels=1, dtype="int16", samplerate=self.sample_rate)
            self._stream = sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="int16",
                                          blocksize=self.frame_len, device=self.device, callback=self._callback)
            self._stream.start()
        except Exception as exc:  # PortAudioError, ValueError for a bad device...
            self._stream = None
            raise MicError(str(exc)) from exc

    def close(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop(); self._stream.close()
            except Exception:
                pass
            self._stream = None

    def _callback(self, indata, frames, time_info, status) -> None:
        frame = indata[:, 0].copy() if indata.ndim > 1 else indata.copy()
        with self._lock:
            if self._capturing:
                self._q.put(frame)
            else:
                self._preroll.append(frame)

    # -- push-to-talk ------------------------------------------------------------------------
    def begin(self) -> None:
        """Start collecting audio (including the short pre-roll)."""
        with self._lock:
            while not self._q.empty():
                self._q.get_nowait()
            for f in self._preroll:
                self._q.put(f)
            self._preroll.clear()
            self._capturing = True

    def end(self) -> Recording:
        """Stop collecting and return what was recorded."""
        time.sleep(0.12)                       # catch the tail of the last word
        with self._lock:
            self._capturing = False
        frames = []
        while not self._q.empty():
            frames.append(self._q.get_nowait())
        return self._make(frames)

    # -- hands-free (for a future wake word) ---------------------------------------------------
    def record_until_silence(self, silence_ms: int = 800, wait_for_speech_s: float = 6.0, max_s: float = 30.0) -> Recording:
        """Record until you stop talking. Returns an empty recording if nobody speaks in time."""
        self.begin()
        vad, frames, heard, quiet_ms, started = EnergyVAD(), [], False, 0, time.monotonic()
        try:
            while time.monotonic() - started < max_s:
                try:
                    f = self._q.get(timeout=0.5)
                except queue.Empty:
                    continue
                frames.append(f)
                if vad.is_speech(f):
                    heard, quiet_ms = True, 0
                elif heard:
                    quiet_ms += FRAME_MS
                    if quiet_ms >= silence_ms:
                        break
                elif time.monotonic() - started > wait_for_speech_s:
                    break
        finally:
            with self._lock:
                self._capturing = False
        return self._make(frames)

    MAX_SECONDS = 120          # safety cap: Whisper uploads have a size limit, and nobody talks this long

    def _make(self, frames: list) -> Recording:
        if not frames:
            return Recording(np.zeros(0, dtype=np.int16), self.sample_rate, 0)
        frames = frames[: int(self.MAX_SECONDS * 1000 / FRAME_MS)]
        vad = EnergyVAD()
        flags = [vad.is_speech(f) for f in frames]
        speech_ms = sum(flags) * FRAME_MS
        # Trim long silence at both ends (keeps uploads small and Whisper accurate), with a little padding.
        if any(flags):
            pad = 300 // FRAME_MS
            first = max(0, flags.index(True) - pad)
            last = min(len(frames), len(flags) - flags[::-1].index(True) + pad)
            frames = frames[first:last]
        return Recording(np.concatenate(frames).astype(np.int16), self.sample_rate, speech_ms)


# ------------------------------------------------------------------------------------------
# Triggers: how you tell Jarvis to start and stop listening
# ------------------------------------------------------------------------------------------

class Trigger(ABC):
    prompt = ""            # shown while Jarvis is waiting
    stop_prompt = ""       # shown while recording

    @abstractmethod
    def wait_for_start(self) -> str | None:
        """Block until you want to talk. Return typed text instead, if you typed a message."""

    @abstractmethod
    def wait_for_stop(self) -> None:
        """Block until you've finished talking."""

    def close(self) -> None:
        pass


class EnterTrigger(Trigger):
    prompt = "Press Enter to talk (or type a message and press Enter)"
    stop_prompt = "Listening… press Enter when you're done"

    def wait_for_start(self) -> str | None:
        line = input()
        return line.strip() or None

    def wait_for_stop(self) -> None:
        input()


class HoldKeyTrigger(Trigger):
    """Hold a key while you talk. Needs `pynput`; on macOS, allow your terminal under
    System Settings → Privacy & Security → Accessibility (and Input Monitoring)."""

    def __init__(self, key: str = "space", min_press_ms: int = 250) -> None:
        try:
            from pynput import keyboard
        except Exception as exc:
            raise MicError(f"Hold-to-talk needs the keyboard library to work here ({exc}). Use PTT_MODE=enter instead.") from exc
        self._keyboard = keyboard
        self.key = parse_key(key, keyboard)
        self.min_press = min_press_ms / 1000
        self.prompt = f"Hold {key.upper()} to talk"
        self.stop_prompt = f"Listening… let go of {key.upper()} when you're done"
        self._down = threading.Event()
        self._up = threading.Event()
        self._pressed_at = 0.0
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.start()

    def _matches(self, k) -> bool:
        if k == self.key:
            return True
        return getattr(k, "char", None) is not None and getattr(self.key, "char", None) == getattr(k, "char", "").lower()

    def _on_press(self, k) -> None:
        if self._matches(k) and not self._down.is_set():
            self._pressed_at = time.monotonic()
            self._up.clear()
            self._down.set()

    def _on_release(self, k) -> None:
        if self._matches(k):
            self._down.clear()
            self._up.set()

    def wait_for_start(self) -> str | None:
        self._up.clear()
        self._down.wait()
        return None

    def wait_for_stop(self) -> None:
        self._up.wait()

    def was_tap(self) -> bool:
        """True if the key was only tapped (e.g. you were typing a space somewhere else)."""
        return time.monotonic() - self._pressed_at < self.min_press

    def close(self) -> None:
        self._listener.stop()


def parse_key(name: str, keyboard):
    name = name.strip().lower()
    aliases = {"ctrl": "ctrl_l", "right ctrl": "ctrl_r", "right_ctrl": "ctrl_r", "alt": "alt_l", "right alt": "alt_r",
               "right_alt": "alt_r", "option": "alt_l", "cmd": "cmd", "command": "cmd", "caps lock": "caps_lock"}
    name = aliases.get(name, name).replace(" ", "_")
    if len(name) == 1:
        return keyboard.KeyCode.from_char(name)
    if hasattr(keyboard.Key, name):
        return getattr(keyboard.Key, name)
    raise ValueError(f"Unknown key {name!r}. Try: space, f9, right_ctrl, right_alt, caps_lock, or a letter.")
