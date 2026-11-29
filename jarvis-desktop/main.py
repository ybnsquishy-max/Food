"""Jarvis: a voice assistant in your terminal.

    python main.py            talk with push-to-talk (Enter by default)
    python main.py --text     type instead of talking (no microphone needed)
    python main.py --mute     print replies instead of speaking them (no ElevenLabs needed)
    python main.py -v         also show how long each stage takes
"""
from __future__ import annotations

import argparse
import logging
import queue
import re
import sys
import threading
import time

import groq

import ui
from audio_in import EnterTrigger, HoldKeyTrigger, MicError, Recorder, Trigger
from config import ConfigError, Settings, load_settings
from llm import Brain, LLMError
from models import ModelError, available_models, choose
from personality import Personality
from stt import STTError, Transcriber
from tts import SentenceSplitter, Speaker, TTSError, system_say

GREETING = "Jarvis online. What can I do for you?"
FAREWELL = "Goodbye. I'll be here when you need me."

_FRIENDLY = {
    "connection": "Sorry, I lost my connection for a second. Try me again.",
    "auth": "My {service} key isn't working. Have a look at the .env file.",
    "rate_limit": "I'm being rate limited. Give me a few seconds and try again.",
    "quota": "I've run out of ElevenLabs voice credit for now.",
    "voice": "I can't find my voice on ElevenLabs. Check the voice ID.",
    "plan": "The voice I'm set to use needs a paid ElevenLabs plan, so I'll use this one for now.",
    "other": "Sorry, something went wrong on my end. Try that again.",
}


def friendly(exc: Exception, service: str) -> str:
    return _FRIENDLY.get(getattr(exc, "kind", "other"), _FRIENDLY["other"]).format(service=service)


def is_exit(text: str) -> bool:
    """'Goodbye' or 'shut down' on its own (a short phrase) ends the session; 'how do I shut down my PC' doesn't."""
    words = re.findall(r"[a-z']+", text.lower())
    return 0 < len(words) <= 6 and bool(re.search(r"\b(good ?bye|shut ?down)\b", " ".join(words)))


class Jarvis:
    def __init__(self, settings: Settings, *, mute: bool = False, verbose: bool = False,
                 client: groq.Groq | None = None, speaker: Speaker | None = None) -> None:
        self.settings = settings
        self.mute = mute
        self.verbose = verbose
        self.client = client or groq.Groq(api_key=settings.groq_api_key, base_url=settings.groq_base_url,
                                          max_retries=1, timeout=30)
        self.speaker = None if mute else speaker or Speaker(
            settings.elevenlabs_api_key, settings.voice_id, settings.tts_model, settings.tts_sample_rate,
            settings.speaker_device, settings.elevenlabs_base_url)
        self.brain: Brain | None = None
        self.stt: Transcriber | None = None

    # -- setup ---------------------------------------------------------------------------------
    def start(self) -> bool:
        """Pick models and check the services. Returns False if Jarvis can't run."""
        try:
            choice = choose(available_models(self.client), self.settings.stt_model, self.settings.llm_model)
        except ModelError as exc:
            hint = {"auth": "Check GROQ_API_KEY in your .env file.",
                    "connection": "Check your internet connection."}.get(exc.kind, "")
            ui.error(f"{exc} {hint}".strip())
            system_say("I can't reach my brain right now. " + ("Check the Groq key." if exc.kind == "auth" else "Check the internet connection."))
            return False
        for n in choice.notes:
            ui.note(n)
        self.stt = Transcriber(self.client, choice.stt, self.settings.language)
        self.brain = Brain(self.client, choice.llm, Personality(self.settings.personality_file), self.settings.history_turns)
        ui.note(f"Brain: {choice.llm} · Ears: {choice.stt}" + ("" if self.mute else f" · Voice: {self.settings.voice_id} ({self.settings.tts_model})"))
        if self.speaker:
            try:
                self.speaker.check()
            except TTSError as exc:
                ui.error(f"ElevenLabs: {exc}")
        return True

    # -- speaking ------------------------------------------------------------------------------
    def say(self, text: str) -> None:
        """Say a fixed line (greetings, error messages)."""
        ui.jarvis_start(); ui.jarvis_part(text); ui.jarvis_end()
        if self.mute:
            return
        try:
            self.speaker.say(text)
        except TTSError as exc:
            ui.error(f"Voice problem: {exc}")
            system_say(text)

    def reply(self, text: str, cancel: threading.Event | None = None) -> None:
        """Think about `text` and answer out loud, speaking each sentence as soon as it's written."""
        cancel = cancel or threading.Event()
        t0 = time.perf_counter()
        marks: dict[str, float] = {}
        sentence_q: queue.Queue = queue.Queue()

        def produce() -> None:
            splitter = SentenceSplitter()
            try:
                for piece in self.brain.respond(text, cancel, on_first_token=lambda: marks.setdefault("token", time.perf_counter())):
                    for s in splitter.feed(piece):
                        marks.setdefault("sentence", time.perf_counter())
                        sentence_q.put(s)
                for s in splitter.flush():
                    marks.setdefault("sentence", time.perf_counter())
                    sentence_q.put(s)
            except Exception as exc:                  # LLMError, or anything unexpected
                sentence_q.put(exc)
            finally:
                sentence_q.put(None)

        def sentences():
            while True:
                item = sentence_q.get()
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                yield item

        started = []

        def show(sentence: str) -> None:
            if not started:
                started.append(True)
                ui.status("speaking" if not self.mute else "ready", "" if not self.mute else "(muted)")
                ui.jarvis_start()
            ui.jarvis_part(sentence)

        producer = threading.Thread(target=produce, name="llm", daemon=True)
        producer.start()
        try:
            if self.mute:
                for s in sentences():
                    show(s)
            else:
                self.speaker.speak(sentences(), cancel,
                                   on_first_audio=lambda: marks.setdefault("audio", time.perf_counter()),
                                   on_sentence=show)
            if started:
                ui.jarvis_end()
        except LLMError as exc:
            if started:
                ui.jarvis_end()
            ui.error(f"Groq: {exc}")
            self.say(friendly(exc, "Groq"))
        except TTSError as exc:
            # The words are fine but the voice failed: show the rest of the reply, and apologise with the backup voice.
            producer.join(timeout=30)
            for s in _drain(sentence_q):
                show(s)
            if started:
                ui.jarvis_end()
            ui.error(f"ElevenLabs: {exc}")
            system_say(friendly(exc, "ElevenLabs"))
        if self.verbose:
            f = lambda k: f"{marks[k] - t0:.2f}s" if k in marks else "—"
            ui.latency(f"first token {f('token')} · first sentence {f('sentence')} · first audio {f('audio')} · total {time.perf_counter() - t0:.2f}s")

    # -- listening -----------------------------------------------------------------------------
    def listen(self, trigger: Trigger, recorder: Recorder) -> str | None:
        ui.status("ready", trigger.prompt)
        typed = trigger.wait_for_start()
        if typed:
            return typed
        recorder.begin()
        ui.status("listening", trigger.stop_prompt)
        trigger.wait_for_stop()
        rec = recorder.end()
        if getattr(trigger, "was_tap", lambda: False)():
            return None
        if not rec.has_speech:
            ui.note("(I didn't hear anything — check your mic if that keeps happening)")
            return None
        ui.status("thinking", "transcribing…")
        t0 = time.perf_counter()
        try:
            text = self.stt.transcribe(rec)
        except STTError as exc:
            ui.error(f"Groq Whisper: {exc}")
            self.say(friendly(exc, "Groq"))
            return None
        if self.verbose:
            ui.latency(f"speech-to-text {time.perf_counter() - t0:.2f}s ({rec.duration_ms / 1000:.1f}s of audio)")
        if not text:
            ui.note("(couldn't make out any words)")
            return None
        ui.you(text)
        return text

    # -- main loop -----------------------------------------------------------------------------
    def run(self, text_mode: bool = False) -> None:
        recorder = trigger = None
        if not text_mode:
            try:
                recorder = Recorder(self.settings.sample_rate, self.settings.mic_device)
                recorder.open()
            except MicError as exc:
                ui.error(f"Microphone: {exc}")
                self.say("I can't get at a microphone, so let's type for now. Check that one's plugged in and allowed in your privacy settings.")
                recorder, text_mode = None, True
            if recorder:
                trigger = EnterTrigger()
                if self.settings.ptt_mode == "hold":
                    try:
                        trigger = HoldKeyTrigger(self.settings.ptt_key)
                    except (MicError, ValueError) as exc:
                        ui.error(f"Hold-to-talk: {exc}")
                        ui.note("Using Enter to start and stop instead. (On macOS, allow your terminal under "
                                "Privacy & Security → Accessibility and Input Monitoring.)")

        self.say(GREETING)
        try:
            while True:
                if text_mode:
                    ui.status("ready", "type a message (or 'goodbye')")
                    try:
                        text = input(ui._c("1", "You: ")).strip()
                    except EOFError:
                        break
                else:
                    text = self.listen(trigger, recorder)
                if not text:
                    continue
                if is_exit(text):
                    self.say(FAREWELL)
                    break
                ui.status("thinking")
                self.reply(text)
        except KeyboardInterrupt:
            print()
            ui.note("Bye.")
        finally:
            if trigger:
                trigger.close()
            if recorder:
                recorder.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Jarvis, your voice assistant.")
    ap.add_argument("--text", action="store_true", help="type instead of speaking (no microphone needed)")
    ap.add_argument("--mute", action="store_true", help="print replies instead of speaking them (no ElevenLabs needed)")
    ap.add_argument("-v", "--verbose", action="store_true", help="show how long each stage takes")
    args = ap.parse_args(argv)

    try:
        settings = load_settings(need_voice=not args.mute)
    except ConfigError as exc:
        ui.error(str(exc))
        return 1
    logging.basicConfig(level=getattr(logging, settings.log_level, logging.WARNING), format="%(levelname)s %(name)s: %(message)s")

    jarvis = Jarvis(settings, mute=args.mute, verbose=args.verbose or settings.log_level == "INFO")
    if not jarvis.start():
        return 1
    jarvis.run(text_mode=args.text)
    return 0


def _drain(q: queue.Queue) -> list[str]:
    """Whatever sentences are still waiting in the queue (without blocking)."""
    out = []
    while True:
        try:
            item = q.get_nowait()
        except queue.Empty:
            return out
        if isinstance(item, str):
            out.append(item)


if __name__ == "__main__":
    sys.exit(main())
