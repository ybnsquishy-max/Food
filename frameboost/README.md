# FrameBoost

A free, open gaming optimizer for Windows 10 and 11 that only does things it can explain and undo.

- **Nothing changes until you tick it.** Every tweak says what it does and how risky it is (safe / moderate).
- **Everything is reversible.** Before the first change FrameBoost makes a **System Restore point**, and before *each* change it saves the original setting to `%ProgramData%\FrameBoost\backup.json`. Every tweak has its own **Undo** button, plus there's **Undo all**. Undo works after a restart too.
- **Everything is logged** in plain text: `%ProgramData%\FrameBoost\frameboost.log` (also shown in the app under *Change log*).
- **No fake claims.** FrameBoost never shows "FPS boosted!". The benchmark (coming next) measures real frame rates with PresentMon, before and after.
- **Off limits, always:** Windows Defender, Windows Update, CPU security mitigations (Spectre/Meltdown), drivers, services and anything anti-cheat software (Vanguard, Easy Anti-Cheat, BattlEye) watches. FrameBoost never touches game files or game processes' memory.

## Status

| Feature | Status |
|---|---|
| System scan (CPU, GPU and driver, RAM, storage, Windows, power plan, Game Mode, startup apps, battery) with warnings | ✅ |
| Restore point + JSON backup + per-tweak Undo + Undo all + change log | ✅ |
| Tweak: High / Ultimate Performance power plan | ✅ |
| Tweak: Game Mode on | ✅ |
| Tweaks: Xbox Game Bar capture off, visual effects for performance, mouse acceleration off, temp/shader cache clean, startup apps | Next |
| Game launcher (close approved apps, High priority, restore on exit) | Next |
| Benchmark with PresentMon (average FPS, 1% lows, frame-time graph, history) | Next |
| Drivers & in-game settings tips | Next |

## Download

**[FrameBoost.exe (latest test build)](https://github.com/ybnsquishy-max/Food/releases/download/frameboost-latest/FrameBoost.exe)**: one file, nothing to install. It's built automatically on a fresh Windows machine by `.github/workflows/frameboost.yml`, which first runs the tests and a real-Windows self-test (scan, apply both tweaks, undo, check everything is back). Its SHA256 checksum is published next to it on the [release page](https://github.com/ybnsquishy-max/Food/releases/tag/frameboost-latest).

Try it first with `FrameBoost.exe --demo`, which uses a pretend PC and changes nothing. (Or `python FrameBoost.py --self-test` prints what FrameBoost sees on your PC without changing anything.)

## Run it from source

You need **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/) (tick *Add python.exe to PATH*).

```powershell
cd frameboost
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe FrameBoost.py
```

Windows asks for administrator rights (UAC). That's needed to create a restore point and change system settings.

**Try it safely first:** `python FrameBoost.py --demo` runs the whole app against a pretend PC. Nothing on your computer is changed.

## Build the single FrameBoost.exe

```powershell
cd frameboost
.\build.ps1
```

This installs the build tools into `.venv`, runs the tests, and creates `dist\FrameBoost.exe` with PyInstaller (`--onefile --windowed --uac-admin`). The `.exe` asks for admin rights when it opens. If PowerShell refuses to run the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

**About antivirus warnings:** the `.exe` isn't code-signed (that needs a paid certificate). Windows SmartScreen may say "Windows protected your PC" (choose **More info → Run anyway**), and because it's a one-file PyInstaller app that asks for admin rights, some antivirus tools flag it out of caution. The source is all here to read. If that bothers you, run it from source as above.

## What each tweak changes

| Tweak | Exactly what changes | Undo |
|---|---|---|
| **High performance power plan** (safe) | Runs `powercfg /setactive` to High Performance or Ultimate Performance. If that plan is hidden on your PC (common on laptops), it first copies it from the Windows template with `powercfg /duplicatescheme`. | Switches back to your previous plan (or Balanced if you've deleted it since) and deletes the plan FrameBoost created. |
| **Turn on Game Mode** (safe) | `HKCU\Software\Microsoft\GameBar` → `AutoGameModeEnabled` = 1 and `AllowAutoGameMode` = 1, but only values that aren't already on. Game Mode is on by default in Windows 10/11, so on most PCs this changes nothing. | Restores the old values, or removes them if they weren't there before. |

## If the restore point can't be made

Windows only allows **one restore point every 24 hours**, and System Restore must be switched on for your C: drive (*Control Panel → System → System Protection*). If Windows refuses, FrameBoost tells you why and asks whether to continue with just its own backup. It never switches System Restore on or changes the 24-hour limit for you.

## Files

| File | Job |
|---|---|
| `FrameBoost.py` | Entry point: admin rights, logging, starts the window |
| `frameboost/scan.py` | System scan and warnings |
| `frameboost/tweaks.py` | The tweaks and the engine that applies and undoes them |
| `frameboost/backup.py` | Backup file, Undo, and System Restore points |
| `frameboost/gui.py` | The CustomTkinter window |
| `frameboost/system.py` | The only code that touches the registry or runs commands (with in-memory stand-ins for tests) |
| `frameboost/elevation.py` | Admin rights / UAC |
| `frameboost/demo.py` | The pretend PC used by `--demo` and the tests |
| `frameboost/launcher.py`, `benchmark.py` | Coming next |

## Tests

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests -q
```

The tests cover the backup and restore logic in detail: every registry value type, values that didn't exist, keys FrameBoost created, re-applying without losing the original, failed undo being retryable, a damaged backup file never being overwritten, Undo after a restart, power plans that had to be created, rolling back a half-applied tweak, and restore-point refusals. They run anywhere (no Windows needed) using the in-memory stand-ins.

## Good to know

- If you sign in with a standard (non-admin) account and type an admin's password at the UAC prompt, Windows runs FrameBoost as that admin. Per-user settings like Game Mode then apply to the admin's profile, not yours. Use FrameBoost from an account that's an administrator.
