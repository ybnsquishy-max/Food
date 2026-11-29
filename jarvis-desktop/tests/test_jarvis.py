"""Automated tests. Run with:  python -m pytest tests -q

They use stand-in Groq/ElevenLabs services (tests/fake_services.py) and fake audio devices,
so they need no keys, no network, no microphone and no speakers.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import main  # noqa: E402
from audio_in import Recorder, Recording  # noqa: E402
from config import ConfigError, Settings, load_settings  # noqa: E402
from fake_services import FakePlayer, FakeServices  # noqa: E402
from llm import Brain, LLMError  # noqa: E402
from models import choose  # noqa: E402
from personality import Personality  # noqa: E402
from tts import SentenceSplitter, Speaker, TTSError, clean_for_speech  # noqa: E402


# ------------------------------------------------------------------------------------------
# fixtures
# ------------------------------------------------------------------------------------------

@pytest.fixture
def fake():
    svc = FakeServices()
    yield svc
    svc.close()


def make_settings(fake: FakeServices, **over) -> Settings:
    base = dict(groq_api_key="gsk_test", elevenlabs_api_key="el_test", groq_base_url=fake.url,
                elevenlabs_base_url=fake.url, personality_file=ROOT / "personality.txt")
    base.update(over)
    return Settings(**base)


def make_jarvis(fake: FakeServices, players: list | None = None, **over) -> main.Jarvis:
    s = make_settings(fake, **over)
    players = players if players is not None else []

    def new_player():
        p = FakePlayer(s.tts_sample_rate)
        players.append(p)
        return p

    speaker = Speaker(s.elevenlabs_api_key, s.voice_id, s.tts_model, s.tts_sample_rate,
                      base_url=s.elevenlabs_base_url, player_factory=new_player)
    j = main.Jarvis(s, speaker=speaker)
    assert j.start()
    return j


@pytest.fixture(autouse=True)
def no_system_voice(monkeypatch):
    """Record backup-voice use instead of making noise."""
    said = []
    monkeypatch.setattr(main, "system_say", lambda text: said.append(text) or True)
    return said


# ------------------------------------------------------------------------------------------
# the full loop
# ------------------------------------------------------------------------------------------

def test_full_reply_streams_sentences_to_elevenlabs_while_llm_still_writing(fake, capsys):
    fake.reply = ("Right away. " + "This sentence is here to make the reply long enough to measure. " * 3 + "Done.")
    fake.token_delay = 0.03
    players = []
    j = make_jarvis(fake, players)
    j.reply("hello there")

    tts = fake.log("tts")
    assert [r["text"] for r in tts][0] == "Right away."
    assert len(tts) == 5                                         # one request per sentence
    assert all(r["voice"] == "wDsJlOXPqcvIUKdLXjDs" and r["model"] == "eleven_flash_v2_5" and r["format"] == "pcm_24000"
               and r["key"] == "el_test" for r in tts)
    last_token = max(r["t"] for r in fake.log("chat_token"))
    assert tts[0]["t"] < last_token - 0.3, "first sentence should go to ElevenLabs long before the LLM finishes"
    assert players and players[0].first_write < last_token, "audio should start playing before the reply is fully written"
    assert players[0].odd_writes == 0                            # PCM split mid-sample is re-joined correctly
    assert players[0].finished and not players[0].aborted
    out = capsys.readouterr().out
    assert "Speaking" in out and "Jarvis:" in out and "Right away." in out


def test_chat_request_uses_personality_history_and_fast_settings(fake):
    j = make_jarvis(fake)
    for i in range(13):
        j.brain.turns.append([{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": f"a{i}"}])
    j.reply("latest question")
    body = fake.log("chat")[-1]["body"]
    msgs = body["messages"]
    assert msgs[0]["role"] == "system" and "You are Jarvis" in msgs[0]["content"]
    users = [m["content"] for m in msgs if m["role"] == "user"]
    assert users[-1] == "latest question" and len(users) == 11 and users[0] == "q3"   # last 10 turns + this one
    assert body["model"] == "openai/gpt-oss-20b"                  # no Llama on the fake account
    assert body["reasoning_effort"] == "low" and body["include_reasoning"] is False and body["stream"] is True
    assert "tools" not in body                                    # tools come later
    assert len(j.brain.turns) == 10                               # history is trimmed


def test_whisper_receives_wav_and_returns_text(fake):
    j = make_jarvis(fake)
    t = np.arange(16000) / 16000
    speech = (np.sin(2 * np.pi * 220 * t) * 8000).astype(np.int16)
    text = j.stt.transcribe(Recording(speech, 16000, 1000))
    assert text == "what's the weather like"
    r = fake.log("stt")[-1]
    assert r["has_wav"] and r["model"] == "whisper-large-v3-turbo" and r["language"] == "en" and r["auth"] == "Bearer gsk_test"


def test_cli_text_mode_end_to_end_and_goodbye(fake, tmp_path):
    env = {**os.environ, "GROQ_API_KEY": "gsk_test", "GROQ_BASE_URL": fake.url, "NO_COLOR": "1",
           "ELEVENLABS_API_KEY": "", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, "main.py", "--text", "--mute", "-v"], cwd=ROOT, env=env,
                       input="hello jarvis\ngoodbye\n", capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert "Jarvis online" in p.stdout
    assert "Sure thing." in p.stdout and "Bring a jacket" in p.stdout
    assert "Goodbye. I'll be here when you need me." in p.stdout
    assert "first token" in p.stdout                                    # -v latency line
    assert len(fake.log("chat")) == 1                                   # "goodbye" didn't go to the LLM


# ------------------------------------------------------------------------------------------
# errors: friendly words out loud instead of crashes
# ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("code,expected", [(500, "lost my connection"), (429, "rate limited"), (401, "key isn't working")])
def test_llm_failures_are_spoken_not_crashes(fake, code, expected):
    j = make_jarvis(fake)
    fake.fail["chat"] = code
    j.reply("hello")
    spoken = [r["text"] for r in fake.log("tts")]
    assert any(expected in t for t in spoken), spoken


def test_stream_dropping_mid_reply_is_handled(fake):
    j = make_jarvis(fake)
    fake.fail["chat_drop"] = True
    j.reply("hello")
    assert any("lost my connection" in r["text"] for r in fake.log("tts"))


def test_voice_failure_falls_back_to_computer_voice_and_still_shows_text(fake, capsys, no_system_voice):
    j = make_jarvis(fake)
    fake.fail["tts"] = 429
    j.reply("hello")
    out = capsys.readouterr()
    assert "Bring a jacket" in out.out                                   # the reply is still shown
    assert "ElevenLabs" in out.err and no_system_voice and "rate limited" in no_system_voice[-1]


def test_out_of_elevenlabs_credit_message(fake, no_system_voice):
    j = make_jarvis(fake)
    fake.fail.update(tts=401, quota=True)
    j.reply("hello")
    assert "run out of ElevenLabs" in no_system_voice[-1]


def test_voice_needing_paid_plan_is_explained(fake, capsys, no_system_voice):
    j = make_jarvis(fake)
    fake.fail["tts"] = "tier"
    j.reply("hello")
    err = capsys.readouterr().err
    assert "needs a paid ElevenLabs plan" in err and "ELEVENLABS_VOICE_ID" in err
    assert "paid ElevenLabs plan" in no_system_voice[-1]


def test_bad_groq_key_at_startup_fails_cleanly(fake, no_system_voice, capsys):
    fake.fail["models"] = 401
    s = make_settings(fake)
    j = main.Jarvis(s, speaker=Speaker("k", s.voice_id, base_url=fake.url, player_factory=FakePlayer))
    assert j.start() is False
    assert "GROQ_API_KEY" in capsys.readouterr().err and "Groq key" in no_system_voice[-1]


def test_stt_rate_limit_is_spoken(fake):
    j = make_jarvis(fake)
    fake.fail["stt"] = 429

    class OneShot:
        prompt = stop_prompt = ""
        def wait_for_start(self): return None
        def wait_for_stop(self): pass

    rec = Recorder()
    rec.end = lambda: Recording(np.full(16000, 5000, dtype=np.int16), 16000, 1000)
    rec.begin = lambda: None
    assert j.listen(OneShot(), rec) is None
    assert any("rate limited" in r["text"] for r in fake.log("tts"))


def test_missing_keys_explained(tmp_path, monkeypatch):
    for k in ("GROQ_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    empty = tmp_path / ".env"
    empty.write_text("")
    with pytest.raises(ConfigError, match="GROQ_API_KEY and ELEVENLABS_API_KEY"):
        load_settings(env_file=empty)
    monkeypatch.setenv("GROQ_API_KEY", "x")
    s = load_settings(need_voice=False, env_file=empty)
    assert s.voice_id == "wDsJlOXPqcvIUKdLXjDs" and s.ptt_mode == "enter"


# ------------------------------------------------------------------------------------------
# pieces
# ------------------------------------------------------------------------------------------

def test_model_choice():
    c = choose(["whisper-large-v3", "whisper-large-v3-turbo", "llama-3.3-70b-versatile", "openai/gpt-oss-20b"])
    assert (c.stt, c.llm, c.notes) == ("whisper-large-v3-turbo", "llama-3.3-70b-versatile", [])
    c = choose(["whisper-large-v3", "openai/gpt-oss-120b", "openai/gpt-oss-20b", "meta-llama/llama-guard-4-12b"])
    assert c.stt == "whisper-large-v3" and c.llm == "openai/gpt-oss-20b" and "No Llama" in c.notes[0]
    c = choose(["whisper-large-v3", "meta-llama/llama-4-scout-17b-16e-instruct"])
    assert c.llm == "meta-llama/llama-4-scout-17b-16e-instruct"
    c = choose(["whisper-large-v3"], "whisper-large-v3", "my-model")
    assert c.llm == "my-model" and any("isn't in your Groq model list" in n for n in c.notes)


@pytest.mark.parametrize("text,exit_", [("Goodbye", True), ("goodbye jarvis!", True), ("Shut down.", True),
                                        ("OK, shutdown now", True), ("How do I shut down my Mac without losing my work?", False),
                                        ("good morning", False), ("", False)])
def test_exit_phrases(text, exit_):
    assert main.is_exit(text) is exit_


def test_sentence_splitter():
    sp = SentenceSplitter()
    out = []
    for piece in ["Hello Dr. Smith, ", "nice to see you. It's 3", ".5 degrees", " out! What now", "? Fine"]:
        out += sp.feed(piece)
    out += sp.flush()
    assert out == ["Hello Dr. Smith, nice to see you.", "It's 3.5 degrees out!", "What now?", "Fine"]
    sp = SentenceSplitter()
    first = sp.feed("Well, that is quite the question to be asking at this hour, but let me think it over properly")
    assert first and first[0].endswith(",")                      # long first sentence starts at a comma


def test_clean_for_speech():
    assert clean_for_speech("**Sure!** See [the docs](http://x.y) 🚀\n- one\n- two") == "Sure! See the docs one two"


def test_personality_file_reloads_without_restart(tmp_path):
    f = tmp_path / "p.txt"
    f.write_text("You are Jarvis v1.")
    p = Personality(f)
    assert p.text() == "You are Jarvis v1."
    time.sleep(0.01)
    f.write_text("You are Jarvis v2.")
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert p.text() == "You are Jarvis v2."
    f.unlink()
    assert p.text() == "You are Jarvis v2."                       # keeps the last good version


def _frames(level: float, ms: int, rate=16000):
    n = int(rate * 0.03)
    rng = np.random.default_rng(0)
    return [(rng.standard_normal(n) * level).astype(np.int16).reshape(-1, 1) for _ in range(ms // 30)]


def test_recorder_detects_speech_trims_silence_and_keeps_preroll():
    r = Recorder()
    for f in _frames(50, 600):                 # quiet room before the key press: only ~300 ms pre-roll kept
        r._callback(f, None, None, None)
    r.begin()
    for f in _frames(50, 900) + _frames(4000, 1200) + _frames(50, 1500):
        r._callback(f, None, None, None)
    rec = r.end()
    assert rec.has_speech and 1100 <= rec.speech_ms <= 1300
    assert rec.duration_ms < 2200              # long silences trimmed (1.2 s speech + padding)
    wav = rec.to_wav_bytes()
    assert wav[:4] == b"RIFF" and Recording.from_wav(wav).has_speech


def test_recording_is_capped_at_two_minutes():
    r = Recorder()
    r.begin()
    for f in _frames(4000, 150_000):
        r._callback(f, None, None, None)
    assert r.end().duration_ms <= 120_000


def test_recorder_silence_is_not_speech():
    r = Recorder()
    r.begin()
    for f in _frames(60, 2000):
        r._callback(f, None, None, None)
    assert not r.end().has_speech


def test_record_until_silence_for_future_wake_word():
    r = Recorder()
    feed = _frames(50, 300) + _frames(4000, 900) + _frames(50, 3000)

    def mic():
        time.sleep(0.05)
        for f in feed:
            r._callback(f, None, None, None)
            time.sleep(0.001)
    threading.Thread(target=mic, daemon=True).start()
    t0 = time.monotonic()
    rec = r.record_until_silence(silence_ms=600, wait_for_speech_s=3)
    assert rec.has_speech and time.monotonic() - t0 < 3


def test_speaker_stop_cuts_off_immediately(fake):
    """The hook a future 'interrupt Jarvis' feature will use."""
    fake.tts_ms_per_char = 400
    players = []
    sp = Speaker("k", "voice", base_url=fake.url, player_factory=lambda: players.append(FakePlayer(realtime=1.0)) or players[-1])
    done = threading.Event()
    threading.Thread(target=lambda: (sp.say("A long sentence that would take ages to say out loud."), done.set()), daemon=True).start()
    while not players or players[0].first_write is None:
        time.sleep(0.01)
    t0 = time.perf_counter()
    sp.stop()
    assert done.wait(1.0) and time.perf_counter() - t0 < 0.5 and players[0].aborted
