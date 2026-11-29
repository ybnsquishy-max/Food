"""Speech-to-text with Groq's hosted Whisper."""
from __future__ import annotations

import groq

from audio_in import Recording

# Whisper sometimes "hears" these in near-silence. Ignore them when the clip had almost no speech.
_PHANTOMS = {"thank you.", "thanks for watching!", "thank you for watching.", "you", "bye.", ".", "thanks."}


class STTError(Exception):
    """Transcription failed. `kind`: connection, auth, rate_limit or other."""

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


class Transcriber:
    def __init__(self, client: groq.Groq, model: str, language: str | None = "en") -> None:
        self.client = client
        self.model = model
        self.language = language or None

    def transcribe(self, recording: Recording) -> str:
        try:
            resp = self.client.audio.transcriptions.create(
                file=("speech.wav", recording.to_wav_bytes()),
                model=self.model,
                language=self.language,
                response_format="json",
                temperature=0.0,
            )
        except groq.AuthenticationError as exc:
            raise STTError(str(exc), "auth") from exc
        except groq.RateLimitError as exc:
            raise STTError(str(exc), "rate_limit") from exc
        except (groq.APIConnectionError, groq.InternalServerError) as exc:
            raise STTError(str(exc), "connection") from exc
        except groq.APIError as exc:
            raise STTError(str(exc)) from exc
        text = (getattr(resp, "text", "") or "").strip()
        if text.lower() in _PHANTOMS and recording.speech_ms < 1200:
            return ""
        return text
