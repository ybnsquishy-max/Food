"""Loads Jarvis's personality from personality.txt. Edits take effect on your next question, no restart needed."""
from __future__ import annotations

from pathlib import Path

FALLBACK = "You are Jarvis, a calm, kind personal assistant. Replies are spoken aloud, so keep them to 1-3 short sentences with no markdown."


class Personality:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._mtime: float | None = None
        self._text = FALLBACK

    def text(self) -> str:
        try:
            mtime = self.path.stat().st_mtime
            if mtime != self._mtime:
                content = self.path.read_text(encoding="utf-8").strip()
                self._text = content or FALLBACK
                self._mtime = mtime
        except OSError:
            pass   # keep the last good version (or the fallback) if the file is missing
        return self._text
