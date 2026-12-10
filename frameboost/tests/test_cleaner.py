"""Clean system: sizes first, deletes only junk, never follows links, never touches real files in tests/demo."""
from __future__ import annotations

import logging
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from frameboost import cleaner  # noqa: E402
from frameboost.backup import BackupStore  # noqa: E402
from frameboost.cleaner import CleanCategory, Folder, clean, measure  # noqa: E402
from frameboost.demo import FakeWindows  # noqa: E402
from frameboost.system import MemoryRegistry  # noqa: E402
from frameboost.tweaks import TweakContext  # noqa: E402

LOG = logging.getLogger("frameboost.test")


def ctx(tmp_path, win=None):
    reg = MemoryRegistry({})
    return TweakContext(reg, win or FakeWindows(), BackupStore(tmp_path / "b.json", reg, LOG), LOG)


def _file(path: Path, size: int, age_h: float) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    t = time.time() - age_h * 3600
    os.utime(path, (t, t))
    return path


def test_measure_and_clean_respects_age_pattern_and_links(tmp_path):
    root = tmp_path / "junk"
    old = _file(root / "old.tmp", 1000, 48)
    young = _file(root / "busy-installer.msi", 500, 1)
    thumb = _file(tmp_path / "exp" / "thumbcache_256.db", 300, 0)
    icon = _file(tmp_path / "exp" / "iconcache_32.db", 300, 0)               # not matched by the pattern
    keep = _file(tmp_path / "Documents" / "homework.docx", 10, 100)
    (root / "link").symlink_to(tmp_path / "Documents", target_is_directory=True)
    cat = CleanCategory("t", "T", "", [Folder(root, 24), Folder(tmp_path / "exp", 0, "thumbcache_*.db")])
    c = ctx(tmp_path)
    assert measure(c, cat) == (2, 1300)
    r = clean(c, cat)
    assert r.ok and r.files == 2 and r.bytes == 1300
    assert not old.exists() and not thumb.exists()
    assert young.exists() and icon.exists() and keep.exists()


def test_browser_cache_waits_for_browser_to_close(tmp_path):
    f = _file(tmp_path / "Cache" / "data_1", 100, 0)
    win = FakeWindows()                      # chrome is "running" in the demo PC
    cat = CleanCategory("browser_cache", "B", "", [Folder(tmp_path / "Cache")], close_first=["chrome"])
    r = clean(ctx(tmp_path, win), cat)
    assert not r.ok and "close chrome" in r.message and f.exists()


def test_recycle_bin_and_delivery_optimization_use_windows_commands(tmp_path):
    win = FakeWindows()
    c = ctx(tmp_path, win)
    cats = {x.id: x for x in cleaner.real_categories(allow_non_windows=True)}
    assert measure(c, cats["recycle_bin"]) == (37, 1_240_000_000)
    r = clean(c, cats["recycle_bin"])
    assert r.ok and win.recycle == (0, 0)
    assert clean(c, cats["delivery_opt"]).ok and win.do_cache == (0, 0)


def test_real_list_is_empty_off_windows(monkeypatch):
    monkeypatch.setattr(cleaner, "IS_WINDOWS", False)
    assert cleaner.real_categories() == []


def test_demo_categories_only_touch_the_sandbox(tmp_path, monkeypatch):
    victim = _file(tmp_path / "RealTemp" / "real.tmp", 100, 72)
    monkeypatch.setenv("TEMP", str(victim.parent))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    cats = cleaner.demo_categories()()
    c = ctx(tmp_path)
    total = sum(measure(c, x)[1] for x in cats)
    assert total > 2_000_000_000
    for x in cats:
        if not x.close_first:
            clean(c, x)
    assert victim.exists()
    assert all(f.path.name != "RealTemp" for x in cats for f in x.folders)
