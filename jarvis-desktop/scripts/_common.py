"""Shared setup for the check scripts: lets them import Jarvis's modules and load .env."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import ui  # noqa: E402,F401  (sets up UTF-8 output on Windows)
from config import ConfigError, load_settings  # noqa: E402


def settings(need_voice=True):
    try:
        return load_settings(need_voice=need_voice)
    except ConfigError as exc:
        print(f"Setup problem: {exc}")
        sys.exit(1)
