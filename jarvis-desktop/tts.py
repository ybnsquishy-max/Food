"""Text-to-speech with ElevenLabs streaming, played as it arrives.

The reply is cut into sentences while the LLM is still writing it. Each sentence is sent to
ElevenLabs as soon as it's complete, and its audio (raw PCM) is played chunk by chunk as it
streams back, so Jarvis starts talking long before the whole reply exists. Audio for the next
sentence is fetched while the current one plays, so there are no gaps.

Ready for interruption later: call Speaker.stop() (or set the `cancel` event) to cut him off.
"""
from __future__ import annotations

import logging
import platform
import queue
import re
import shutil
import subprocess
import threading
import time
from typing import Callable, Iterable

import httpx

log = logging.getLogger("jarvis.tts")
_END = object()


class TTSError(Exception):
    """Speech failed. `kind`: connection, auth, quota, rate_limit, voice, audio or other."""

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


# ------------------------------------------------------------------------------------------
# Text helpers
# ------------------------------------------------------------------------------------------

_EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF]+")


def clean_for_speech(text: str) -> str:
    """Remove things that sound silly read aloud (markdown, emoji, bare links)."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "the link", text)
    text = re.sub(r"[*_#`>|~]", "", text)
    text = re.sub(r"^\s*[-•]\s+", "", text, flags=re.M)
    text = _EMOJI.sub("", text)
    return re.sub(r"\s+", " ", text).strip()


class SentenceSplitter:
    """Feed it streamed text; it hands back complete sentences as soon as they're finished."""

    _ABBREV = ("mr.", "mrs.", "ms.", "dr.", "st.", "vs.", "e.g.", "i.e.", "etc.", "approx.", "no.")
    _BOUNDARY = re.compile(r'([.!?…]+["\')\]]*)(\s+)')

    def __init__(self, first_clause_chars: int = 60) -> None:
        self.buf = ""
        self.first = True
        self.first_clause_chars = first_clause_chars   # let a long first sentence start at a comma

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out: list[str] = []
        while True:
            cut = self._find_cut()
            if cut is None:
                break
            sentence, self.buf = self.buf[:cut].strip(), self.buf[cut:].lstrip()
            if sentence:
                out.append(sentence)
                self.first = False
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []

    def _find_cut(self) -> int | None:
        for m in self._BOUNDARY.finditer(self.buf):
            head = self.buf[: m.end(1)]
            word = head.split()[-1].lower() if head.split() else ""
            if word in self._ABBREV or re.fullmatch(r"\d+\.", word) and not head.endswith(".."):
                continue                                    # "Dr." or "3." isn't the end of a sentence
            if len(head.strip()) < 3:
                continue
            return m.end()
        if "\n" in self.buf.strip():
            return self.buf.index("\n", len(self.buf) - len(self.buf.lstrip())) + 1
        # Speed up the very first words of a long opening sentence: cut at a comma.
        if self.first and len(self.buf) > self.first_clause_chars:
            m = re.search(r"[,;:]\s+", self.buf[20:])
            if m:
                return 20 + m.end()
        return None


# ------------------------------------------------------------------------------------------
# Audio output
# ------------------------------------------------------------------------------------------

class SoundDevicePlayer:
    """Plays raw 16-bit mono PCM through the speakers."""

    def __init__(self, sample_rate: int, device: int | str | None = None) -> None:
        try:
            import sounddevice as sd
        except OSError as exc:
            raise TTSError(f"The audio library couldn't load ({exc}). See README: PortAudio.", "audio") from exc
        try:
            self._stream = sd.RawOutputStream(samplerate=sample_rate, channels=1, dtype="int16",
                                              device=device, latency="low")
            self._stream.start()
        except Exception as exc:
            raise TTSError(f"Couldn't open the speakers ({exc}).", "audio") from exc

    def write(self, pcm: bytes) -> None:
        self._stream.write(pcm)

    def finish(self) -> None:
        try:
            self._stream.stop()      # waits for queued audio to finish playing
            self._stream.close()
        except Exception:
            pass

    def abort(self) -> None:
        try:
            self._stream.abort()     # stops immediately
            self._stream.close()
        except Exception:
            pass


# ------------------------------------------------------------------------------------------
# Speaker
# ------------------------------------------------------------------------------------------

class Speaker:
    def __init__(self, api_key: str, voice_id: str, model: str = "eleven_flash_v2_5", sample_rate: int = 24000,
                 device: int | str | None = None, base_url: str = "https://api.elevenlabs.io",
                 player_factory: Callable[[], object] | None = None, http: httpx.Client | None = None) -> None:
        self.voice_id = voice_id
        self.model = model
        self.sample_rate = sample_rate
        self.base_url = base_url.rstrip("/")
        self._player_factory = player_factory or (lambda: SoundDevicePlayer(sample_rate, device))
        # One long-lived connection: saves a TLS handshake on every sentence.
        self.http = http or httpx.Client(headers={"xi-api-key": api_key}, timeout=httpx.Timeout(15.0, read=20.0),
                                         http2=False)
        self._stop = threading.Event()
        self._player = None

    # -- checks ------------------------------------------------------------------------------
    def check(self) -> None:
        """Check the API key and warm up the connection (saves time on the first reply). Raises TTSError."""
        try:
            r = self.http.get(f"{self.base_url}/v1/models")
        except httpx.HTTPError as exc:
            raise TTSError(f"Couldn't reach ElevenLabs ({exc}).", "connection") from exc
        if r.status_code >= 400:
            raise _error_from(r)

    # -- speaking ----------------------------------------------------------------------------
    def say(self, text: str, **kw) -> None:
        self.speak([text], **kw)

    def stop(self) -> None:
        """Stop talking right now (used for interruptions)."""
        self._stop.set()
        player = self._player
        if player is not None:
            player.abort()

    def speak(self, sentences: Iterable[str], cancel: threading.Event | None = None,
              on_first_audio: Callable[[], None] | None = None,
              on_sentence: Callable[[str], None] | None = None) -> None:
        """Speak sentences as they come (the iterable may still be producing them). Blocks until done."""
        self._stop.clear()
        cancel = cancel or threading.Event()
        stopped = lambda: cancel.is_set() or self._stop.is_set()
        audio_q: queue.Queue = queue.Queue(maxsize=256)
        errors: list[TTSError] = []

        def fetch() -> None:
            try:
                for sentence in sentences:
                    if stopped():
                        break
                    spoken = clean_for_speech(sentence)
                    if not spoken:
                        continue
                    audio_q.put(("text", sentence))
                    for chunk in self._stream_pcm(spoken, stopped):
                        audio_q.put(("pcm", chunk))
            except TTSError as exc:
                errors.append(exc)
            except Exception as exc:          # e.g. the sentence source failed (LLM error)
                errors.append(exc)            # type: ignore[arg-type]
            finally:
                audio_q.put((_END, None))

        fetcher = threading.Thread(target=fetch, name="tts-fetch", daemon=True)
        fetcher.start()
        player = None
        leftover = b""
        try:
            while True:
                kind, item = audio_q.get()
                if kind is _END or stopped():
                    break
                if kind == "text":
                    if on_sentence:
                        on_sentence(item)
                    continue
                data = leftover + item
                if len(data) % 2:                       # keep 16-bit samples whole across chunks
                    data, leftover = data[:-1], data[-1:]
                else:
                    leftover = b""
                if not data:
                    continue
                if player is None:
                    player = self._player = self._player_factory()
                    if on_first_audio:
                        on_first_audio()
                player.write(data)
        finally:
            if player is not None:
                if stopped():
                    player.abort()
                else:
                    player.finish()
            self._player = None
            fetcher.join(timeout=2)
        if errors and not stopped():
            raise errors[0]

    def _stream_pcm(self, text: str, stopped: Callable[[], bool]):
        url = f"{self.base_url}/v1/text-to-speech/{self.voice_id}/stream"
        body = {"text": text, "model_id": self.model}
        try:
            with self.http.stream("POST", url, params={"output_format": f"pcm_{self.sample_rate}"}, json=body) as r:
                if r.status_code >= 400:
                    r.read()
                    raise _error_from(r)
                for chunk in r.iter_bytes(4096):
                    if stopped():
                        return
                    if chunk:
                        yield chunk
        except httpx.HTTPError as exc:
            raise TTSError(f"Lost connection to ElevenLabs ({exc}).", "connection") from exc


def _error_from(r: httpx.Response) -> TTSError:
    try:
        detail = r.json().get("detail")
        status = detail.get("status", "") if isinstance(detail, dict) else ""
        message = detail.get("message", "") if isinstance(detail, dict) else str(detail or "")
    except Exception:
        status, message = "", r.text[:200]
    if re.search(r"tier|subscription|upgrade|paid plan", f"{status} {message}", re.I):
        return TTSError("This voice needs a paid ElevenLabs plan. Pick a free voice (set ELEVENLABS_VOICE_ID in .env) "
                        f"or upgrade. ElevenLabs said: {message or status}", "plan")
    if r.status_code == 401 and "quota" in status:
        return TTSError("You're out of ElevenLabs characters for this month.", "quota")
    if r.status_code in (401, 403):
        return TTSError(f"ElevenLabs rejected the API key ({message or status}).", "auth")
    if r.status_code == 404 or "voice" in status:
        return TTSError(f"ElevenLabs couldn't find voice ID {r.url.path.split('/')[-1]!r} ({message or status}).", "voice")
    if r.status_code == 429:
        return TTSError(f"ElevenLabs is rate-limiting ({message or status}).", "rate_limit")
    return TTSError(f"ElevenLabs error {r.status_code}: {message or status}")


# ------------------------------------------------------------------------------------------
# Backup voice for when ElevenLabs itself is the problem
# ------------------------------------------------------------------------------------------

def system_say(text: str) -> bool:
    """Speak with the computer's built-in voice. Returns False if that isn't possible."""
    text = clean_for_speech(text)
    try:
        system = platform.system()
        if system == "Darwin" and shutil.which("say"):
            subprocess.run(["say", text], timeout=30)
            return True
        if system == "Windows":
            ps = ("Add-Type -AssemblyName System.Speech; "
                  "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak([Console]::In.ReadToEnd())")
            subprocess.run(["powershell", "-NoProfile", "-Command", ps], input=text, text=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return True
        for cmd in ("spd-say", "espeak"):
            if shutil.which(cmd):
                subprocess.run([cmd, text], timeout=30)
                return True
    except Exception as exc:
        log.debug("system voice failed: %s", exc)
    return False
