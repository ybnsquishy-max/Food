import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from frameboost import fortnite  # noqa: E402
from frameboost.backup import BackupStore  # noqa: E402
from frameboost.demo import DemoDisplay, FakeWindows, demo_registry  # noqa: E402
from frameboost.logs import setup_logging  # noqa: E402
from frameboost.lowlag import STEPS, make_plan, manual_steps  # noqa: E402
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
