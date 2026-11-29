"""Settings for Jarvis, read from the .env file next to this script (or the environment)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
DEFAULT_VOICE_ID = "wDsJlOXPqcvIUKdLXjDs"
TTS_RATES = (16000, 22050, 24000, 44100)      # raw PCM rates ElevenLabs can stream


class ConfigError(Exception):
    """A required setting is missing or invalid."""


def _get(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _int(name: str, default: int) -> int:
    raw = _get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc


def _device(name: str) -> int | str | None:
    raw = _get(name)
    if raw is None:
        return None
    return int(raw) if raw.isdigit() else raw


@dataclass(frozen=True)
class Settings:
    groq_api_key: str
    elevenlabs_api_key: str = ""
    voice_id: str = DEFAULT_VOICE_ID
    tts_model: str = "eleven_flash_v2_5"
    stt_model: str = "auto"              # "auto" = pick the best Whisper your Groq key can use
    llm_model: str = "auto"              # "auto" = a Llama if your plan has one, else Groq's fast replacement
    ptt_mode: str = "enter"              # "enter" or "hold"
    ptt_key: str = "space"
    language: str = "en"
    history_turns: int = 10
    mic_device: int | str | None = None
    speaker_device: int | str | None = None
    sample_rate: int = 16000             # mic audio sent to Whisper
    tts_sample_rate: int = 24000         # PCM streamed back from ElevenLabs
    log_level: str = "WARNING"
    personality_file: Path = HERE / "personality.txt"
    groq_base_url: str | None = None     # overrides for proxies / tests
    elevenlabs_base_url: str = "https://api.elevenlabs.io"


def load_settings(*, need_voice: bool = True, env_file: str | Path | None = None) -> Settings:
    """Read settings. `need_voice=False` allows running without an ElevenLabs key (--mute)."""
    load_dotenv(env_file or HERE / ".env", override=False)

    missing = [] if _get("GROQ_API_KEY") else ["GROQ_API_KEY"]
    if need_voice and not _get("ELEVENLABS_API_KEY"):
        missing.append("ELEVENLABS_API_KEY")
    if missing:
        raise ConfigError(
            f"Missing {' and '.join(missing)}. Copy .env.example to .env and paste your keys in "
            "(README.md says where to get them)."
        )

    ptt_mode = _get("PTT_MODE", "enter").lower()
    if ptt_mode not in ("enter", "hold"):
        raise ConfigError(f'PTT_MODE must be "enter" or "hold", got {ptt_mode!r}')
    tts_rate = _int("TTS_SAMPLE_RATE", 24000)
    if tts_rate not in TTS_RATES:
        raise ConfigError(f"TTS_SAMPLE_RATE must be one of {TTS_RATES}, got {tts_rate}")
    personality = Path(_get("PERSONALITY_FILE", str(HERE / "personality.txt")))
    if not personality.is_absolute():
        personality = HERE / personality

    return Settings(
        groq_api_key=_get("GROQ_API_KEY", ""),
        elevenlabs_api_key=_get("ELEVENLABS_API_KEY", ""),
        voice_id=_get("ELEVENLABS_VOICE_ID", DEFAULT_VOICE_ID),
        tts_model=_get("TTS_MODEL", Settings.tts_model),
        stt_model=_get("STT_MODEL", Settings.stt_model),
        llm_model=_get("LLM_MODEL", Settings.llm_model),
        ptt_mode=ptt_mode,
        ptt_key=_get("PTT_KEY", Settings.ptt_key).lower(),
        language=_get("LANGUAGE", Settings.language),
        history_turns=_int("HISTORY_TURNS", Settings.history_turns),
        mic_device=_device("MIC_DEVICE"),
        speaker_device=_device("SPEAKER_DEVICE"),
        tts_sample_rate=tts_rate,
        log_level=_get("LOG_LEVEL", Settings.log_level).upper(),
        personality_file=personality,
        groq_base_url=_get("GROQ_BASE_URL"),
        elevenlabs_base_url=_get("ELEVENLABS_BASE_URL", Settings.elevenlabs_base_url).rstrip("/"),
    )
