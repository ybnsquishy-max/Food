"""Terminal output: status indicators and the conversation."""
from __future__ import annotations

import os
import sys
import threading

_lock = threading.Lock()

# Windows terminals need a nudge to show colours, and some still default to a non-UTF-8 code page.
if os.name == "nt":
    os.system("")
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

_COLOR = sys.stdout.isatty() and os.getenv("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


STATUS = {
    "ready":     ("2",    "○ Ready"),
    "listening": ("1;31", "● Listening"),
    "thinking":  ("1;33", "◐ Thinking"),
    "speaking":  ("1;36", "▶ Speaking"),
}


def status(name: str, detail: str = "") -> None:
    code, label = STATUS[name]
    with _lock:
        print(_c(code, label) + (_c("2", f"  {detail}") if detail else ""), flush=True)


def you(text: str) -> None:
    with _lock:
        print(_c("1", "You: ") + text, flush=True)


def jarvis_start() -> None:
    with _lock:
        print(_c("1;36", "Jarvis: "), end="", flush=True)


def jarvis_part(text: str) -> None:
    with _lock:
        print(text + " ", end="", flush=True)


def jarvis_end() -> None:
    with _lock:
        print(flush=True)


def note(text: str) -> None:
    with _lock:
        print(_c("2", text), flush=True)


def error(text: str) -> None:
    with _lock:
        print(_c("31", "! " + text), file=sys.stderr, flush=True)


def latency(text: str) -> None:
    with _lock:
        print(_c("2", "  ⏱ " + text), flush=True)
