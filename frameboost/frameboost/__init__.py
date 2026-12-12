"""FrameBoost: a transparent, reversible gaming optimizer for Windows 10/11."""
__version__ = "0.8.3"
APP_NAME = "FrameBoost"

# Load the tweak list once, here, so importing any single module (even more_tweaks on its own) sees tweaks.py first.
from . import tweaks as _tweaks  # noqa: E402,F401
