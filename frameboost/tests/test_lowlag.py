import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frameboost import fortnite  # noqa: E402
from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import DemoDisplay, FakeWindows, demo_registry  # noqa: E402
from frameboost.logs import setup_logging  # noqa: E402
from frameboost.lowlag import STEPS, fps_cap_to_raise, make_plan, manual_steps  # noqa: E402
from frameboost.network import Connection, Finding, NetworkReport  # noqa: E402
from frameboost.tweaks import TweakContext, TweakEngine  # noqa: E402


def engine(tmp_path, display=None):
    reg = demo_registry()
    log = setup_logging(tmp_path / "l.log")
    d = display or DemoDisplay()
    ctx = TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, log), log,
                       refresh_rates=d.rates, set_refresh=d.set)
    return TweakEngine(ctx), d


def test_refresh_rate_switches_up_and_undo_puts_it_back(tmp_path):
    eng, d = engine(tmp_path)
    t = eng.get("max_refresh")
    assert t.available(eng.ctx) is None
    assert t.status(eng.ctx).applied is False and "144" in t.status(eng.ctx).detail
    res = eng.apply({"max_refresh": None}, lambda m: True)[0]
    assert res.ok and d.hz == 144 and "60 Hz to 144 Hz" in res.message
    assert t.status(eng.ctx).applied
    assert all(r.ok for r in eng.undo("max_refresh"))
    assert d.hz == 60 and not eng.ctx.backup.has_backup("max_refresh")


def test_refresh_rate_already_at_max_changes_nothing(tmp_path):
    eng, d = engine(tmp_path, DemoDisplay(144, 144))
    assert eng.get("max_refresh").status(eng.ctx).applied
    res = eng.apply({"max_refresh": None}, lambda m: True)[0]
    assert res.ok and "nothing changed" in res.message and not eng.ctx.backup.has_backup("max_refresh")


def test_refresh_rate_windows_refuses_leaves_screen_alone(tmp_path):
    d = DemoDisplay(60, 75)
    d.set = lambda hz: False                   # Windows' mode check (CDS_TEST) says no
    eng, _ = engine(tmp_path, d)
    res = eng.apply({"max_refresh": None}, lambda m: True)[0]
    assert not res.ok and "didn't accept 75 Hz" in res.message
    assert d.hz == 60 and not eng.ctx.backup.has_backup("max_refresh")


def test_refresh_rate_unavailable_without_the_real_hooks(tmp_path):
    reg = demo_registry()
    log = setup_logging(tmp_path / "l.log")
    eng = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b.json", reg, log), log))
    assert eng.get("max_refresh").available(eng.ctx)


def test_plan_lists_every_step_and_selects_only_what_changes(tmp_path):
    eng, _ = engine(tmp_path)
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_text(fortnite.SAMPLE_INI, encoding="utf-8")
    plan = make_plan(eng, ini)
    ids = [s.id for s in plan.steps]
    assert ids[:len([i for i in STEPS if i in ids])] == [i for i in STEPS if i in ids]
    assert ids[-1] == "fortnite_settings" and plan.fortnite is not None and plan.fortnite_changes
    assert plan.selected["power_plan"] == "high" and "max_refresh" in plan.selected
    assert all(s.state == "skip" for s in plan.steps if s.id in ("chrome_background", "background_apps"))   # no Chrome, Windows 11
    assert "FrameRateLimit" not in plan.fortnite.values                                                  # your FPS limit is left alone
    # apply it all, then the plan has nothing left to do
    eng.add([plan.fortnite])
    sel = dict(plan.selected, fortnite_settings=None)
    assert all(r.ok for r in eng.apply(sel, lambda m: True))
    again = make_plan(eng, ini)
    assert again.todo == 0 and not again.selected and again.fortnite is None
    # and Undo all puts everything back
    assert all(r.ok for r in eng.undo_all())
    assert make_plan(eng, ini).todo == plan.todo


def test_plan_without_fortnite(tmp_path):
    eng, _ = engine(tmp_path)
    plan = make_plan(eng, None)
    f = plan.steps[-1]
    assert f.id == "fortnite_settings" and f.state == "skip" and plan.fortnite is None


def test_manual_steps_put_network_problems_first():
    report = NetworkReport(Connection(wifi=True), None, None,
                           [Finding("warning", "You're on Wi-Fi.", "Use a network cable"), Finding("good", "Fine.", "")])
    steps = manual_steps(report, nvidia=True)
    assert steps[0][0] == "Use a network cable"
    assert any("Reflex" in s for s, _ in steps) and any("Matchmaking Region" in s for s, _ in steps)
    assert not any("Reflex" in s for s, _ in manual_steps(None, nvidia=False))


def test_fps_cap_is_raised_only_when_far_below_the_screen():
    assert fps_cap_to_raise("60.000000", 144) == 144
    assert fps_cap_to_raise("120.000000", 144) == 144
    assert fps_cap_to_raise("200.000000", 240) == 240
    assert fps_cap_to_raise("30.000000", 60) == 60
    assert fps_cap_to_raise("0.000000", 144) is None          # Unlimited stays Unlimited
    assert fps_cap_to_raise("138.000000", 144) is None        # a G-Sync / Reflex-style cap just under the screen stays
    assert fps_cap_to_raise("224.000000", 240) is None
    assert fps_cap_to_raise("240.000000", 144) is None        # above the screen: left alone
    assert fps_cap_to_raise(None, 144) is None and fps_cap_to_raise("60", None) is None
    assert fps_cap_to_raise("abc", 144) is None


def test_plan_raises_a_low_fortnite_fps_cap_to_the_screen_rate_and_undo_puts_it_back(tmp_path):
    eng, d = engine(tmp_path)                                  # a 144 Hz screen left at 60 Hz
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_text(fortnite.SAMPLE_INI.replace("FrameRateLimit=0.000000", "FrameRateLimit=60.000000"), encoding="utf-8")
    plan = make_plan(eng, ini)
    assert plan.fortnite.values["FrameRateLimit"] == "144.000000"
    assert plan.fortnite_changes[0] == ("Frame rate limit", "60 FPS", "144 FPS")      # listed first in the confirm box
    step = plan.steps[-1]
    assert step.state == "todo" and "frame rate limit (60 FPS → 144 FPS)" in step.detail
    eng.add([plan.fortnite])
    assert all(r.ok for r in eng.apply(dict(plan.selected, fortnite_settings=None), lambda m: True))
    assert d.hz == 144 and fortnite.read_values(ini.read_bytes())["FrameRateLimit"] == "144.000000"
    assert make_plan(eng, ini).todo == 0
    assert all(r.ok for r in eng.undo_all())
    assert d.hz == 60 and fortnite.read_values(ini.read_bytes())["FrameRateLimit"] == "60.000000"


def test_plan_leaves_the_fps_cap_alone_without_screen_info_or_near_the_screen_rate(tmp_path):
    from frameboost.demo import DemoDisplay as D
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_text(fortnite.SAMPLE_INI.replace("FrameRateLimit=0.000000", "FrameRateLimit=138.000000"), encoding="utf-8")
    eng, _ = engine(tmp_path, D(144, 144))
    assert "FrameRateLimit" not in make_plan(eng, ini).fortnite.values
    reg = demo_registry()
    log = setup_logging(tmp_path / "l2.log")
    bare = TweakEngine(TweakContext(reg, FakeWindows(), BackupStore(tmp_path / "b2.json", reg, log), log))
    ini.write_text(fortnite.SAMPLE_INI.replace("FrameRateLimit=0.000000", "FrameRateLimit=60.000000"), encoding="utf-8")
    assert "FrameRateLimit" not in make_plan(bare, ini).fortnite.values


def test_reflex_step_says_why_frameboost_cannot_set_it():
    steps = dict(manual_steps(None, nvidia=True))
    why = next(v for k, v in steps.items() if "Reflex" in k)
    assert "can't switch it on for you" in why
