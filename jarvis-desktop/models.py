"""Pick Groq models that this API key can actually use.

Groq retires models regularly (its Llama models became Enterprise-only in August 2026), so instead
of hard-coding names that may vanish, Jarvis asks Groq for the live model list at startup and picks
the best match. Set STT_MODEL / LLM_MODEL in .env to force a specific model.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import groq

STT_PREFERENCE = ["whisper-large-v3-turbo", "whisper-large-v3"]
# Fast Llamas first (as requested), then Groq's fast general-purpose replacements.
LLM_PREFERENCE = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "openai/gpt-oss-20b", "openai/gpt-oss-120b"]
_NOT_CHAT = re.compile(r"whisper|guard|tts|playai|orpheus|embed|distil|compound", re.I)


class ModelError(Exception):
    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


@dataclass
class Choice:
    stt: str
    llm: str
    notes: list[str] = field(default_factory=list)


def available_models(client: groq.Groq) -> list[str]:
    try:
        resp = client.models.list()
    except groq.AuthenticationError as exc:
        raise ModelError("Groq rejected the API key.", "auth") from exc
    except groq.APIConnectionError as exc:
        raise ModelError("Couldn't reach Groq.", "connection") from exc
    except groq.APIError as exc:
        raise ModelError(f"Couldn't list Groq models: {exc}") from exc
    return [m.id for m in resp.data if getattr(m, "active", True) is not False]


def choose(ids: list[str], stt_setting: str = "auto", llm_setting: str = "auto") -> Choice:
    notes: list[str] = []
    have = set(ids)

    if stt_setting != "auto":
        stt = stt_setting
    else:
        stt = next((m for m in STT_PREFERENCE if m in have), None) or next((m for m in ids if "whisper" in m.lower()), None)
        if not stt:
            raise ModelError("Your Groq account has no Whisper (speech-to-text) model available.")

    if llm_setting != "auto":
        llm = llm_setting
    else:
        chat = [m for m in ids if not _NOT_CHAT.search(m)]
        llamas = [m for m in chat if "llama" in m.lower()]
        llm = next((m for m in LLM_PREFERENCE if m in have), None) or (llamas[0] if llamas else None) or (chat[0] if chat else None)
        if not llm:
            raise ModelError("Your Groq account has no chat model available.")
        if "llama" not in llm.lower():
            notes.append(f"No Llama model is available on your Groq plan (Groq made them Enterprise-only), so I'm using {llm}.")

    if stt not in have:
        notes.append(f"Note: STT_MODEL={stt} isn't in your Groq model list; it may fail.")
    if llm not in have:
        notes.append(f"Note: LLM_MODEL={llm} isn't in your Groq model list; it may fail.")
    return Choice(stt, llm, notes)
