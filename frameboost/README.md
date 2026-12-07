# FrameBoost

A free, open gaming optimizer for Windows 10 and 11 that only does things it can explain and undo.

- **Nothing changes until you tick it.** Every tweak says what it does and how risky it is (safe / moderate).
- **Everything is reversible.** Before the first change FrameBoost makes a **System Restore point**, and before *each* change it saves the original setting to `%ProgramData%\FrameBoost\backup.json`. Every tweak has its own **Undo** button, plus there's **Undo all**. Undo works after a restart too.
- **Everything is logged** in plain text: `%ProgramData%\FrameBoost\frameboost.log` (also shown in the app under *Change log*).
- **No fake claims.** FrameBoost never shows "FPS boosted!". The benchmark (coming next) measures real frame rates with PresentMon, before and after.
- **Off limits, always:** Windows Defender, Windows Update, CPU security mitigations (Spectre/Meltdown), drivers, services and anything anti-cheat software (Vanguard, Easy Anti-Cheat, BattlEye) watches. FrameBoost never touches game program files or game processes' memory (the one game file it edits, on request, is your own Fortnite settings file; see below).

## Status

| Feature | Status |
|---|---|
| System scan (CPU, GPU and driver, RAM, storage, Windows, power plan, Game Mode, startup apps, battery) with warnings | ✅ |
| Restore point + JSON backup + per-tweak Undo + Undo all + change log | ✅ |
| Tweak: High / Ultimate Performance power plan | ✅ |
| Tweak: Game Mode on | ✅ |
| Tweaks: Game Bar background capture off, optimizations for windowed games, hardware-accelerated GPU scheduling, visual effects for performance, mouse acceleration off, temp/shader cache clean | ✅ |
| Auto-update (checks GitHub, asks first, verifies the checksum, keeps the old .exe until the new one is in place) | ✅ |
| Startup apps (switch off what starts with Windows, the same way Task Manager does) | ✅ |
| Game launcher (close approved apps, High priority, high-performance GPU per game, reopen everything after) | ✅ |
| Scan: refresh rate set below what the screen supports, RAM below its rated speed (XMP/EXPO), single-channel RAM, two-GPU laptops | ✅ |
| Ping & network test (router and internet ping, spikes, packet loss, Wi-Fi band and signal, VPN) and nearest-server tips per game | ✅ |
| Benchmark with PresentMon (average FPS, 1% lows, frame-time graph, history) | Next |
| Fortnite: write the Target FPS settings into Fortnite's settings file (backed up, with Undo), and save/load a profile for your other PCs | ✅ |
| Target FPS & tips: pick a game and an FPS target; get in-game settings matched to your graphics card, how to cap FPS, next steps and driver settings (NVIDIA/AMD/Intel) | ✅ |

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
| **Turn off Game Bar background capture** (safe) | `HKCU\System\GameConfigStore\GameDVR_Enabled` = 0, `HKCU\…\GameDVR\AppCaptureEnabled` = 0 (and `HistoricalCaptureEnabled` = 0 if it was on). | Same as above. |
| **Optimizations for windowed games** (safe, Windows 11 22H2+) | Adds `SwapEffectUpgradeEnable=1;` to `HKCU\Software\Microsoft\DirectX\UserGpuPreferences\DirectXUserGlobalSettings`, keeping any other settings in that value. | Restores the exact original text. |
| **Hardware-accelerated GPU scheduling** (moderate, restart) | `HKLM\SYSTEM\CurrentControlSet\Control\GraphicsDrivers\HwSchMode` = 2. | Same as above (restart again). |
| **Visual effects: best performance** (safe, sign out) | `VisualFXSetting` = 3, `UserPreferencesMask` = `90 12 03 80 10 00 00 00`, `MinAnimate` = "0", `TaskbarAnimations`, `ListviewAlphaSelect`, `ListviewShadow`, `EnableAeroPeek` = 0. Smooth fonts and thumbnails are left alone. | Same as above. |
| **Turn off mouse acceleration** (safe, instant) | `HKCU\Control Panel\Mouse` → `MouseSpeed`, `MouseThreshold1`, `MouseThreshold2` = "0", applied live with `SystemParametersInfo`. | Restores and re-applies the old values live. |
| **Clean temporary files** (safe, **can't be undone**) | Deletes files older than a day from `%TEMP%` and `C:\Windows\Temp`; optionally everything in the DirectX/NVIDIA/AMD/Intel shader caches. Skips files in use, never follows links. Doesn't raise FPS; shader caches rebuild (brief stutter). | Not reversible (files are deleted). The restore point doesn't bring back deleted files either. |

Deliberately **not** included: "network throttling", Nagle, CPU priority/"Win32PrioritySeparation", timer-resolution and similar registry tricks found in many optimizers. They have no measurable benefit on modern Windows, and some interfere with anti-cheat.

## Game launcher

Choose a game's `.exe`, tick the background apps to close, and press **Start**:

1. The ticked apps are asked to close (ones that don't respond within 4 seconds, like tray apps, are ended, so save your work first).
2. The game is started through Explorer, so it runs as you rather than as administrator. Or untick "Start the game for me" and launch it from Steam, Epic or Battle.net; FrameBoost waits for it.
3. The game gets **High** priority, never Realtime (which can freeze input and audio). If the game or its anti-cheat refuses, it simply stays at Normal.
4. When the game closes, every app that was closed is reopened. If FrameBoost itself is closed mid-game, it offers to reopen them next time.

Never closed: Windows' own processes, security software (Defender and others), anti-cheat (Vanguard, Easy Anti-Cheat, BattlEye, FACEIT) and game launchers (Steam, Epic, Battle.net, Riot Client, EA, Ubisoft…).

**High-performance GPU for this game** (optional, stays set, undoable) writes `GpuPreference=2;` for the game under `HKCU\Software\Microsoft\DirectX\UserGpuPreferences`, exactly what *Settings → Display → Graphics → High performance* does. On laptops with two graphics chips this is often the biggest FPS fix of all.

## Lowest input lag

Zero delay isn't possible: mouse, PC and screen each take a few milliseconds. The **Lowest input lag** card on the Tweaks page has a **Tick the input-lag tweaks** button that ticks the reversible tweaks that shorten the delay (High performance power plan, Game Mode, Game Bar capture off, windowed-game optimizations, mouse acceleration off). You still press Apply, and each can be undone. The Target FPS page lists each game's own low-delay settings (NVIDIA Reflex On + Boost, fullscreen, V-Sync off, and game-specific ones like VALORANT's Raw Input Buffer and Overwatch 2's Reduce Buffering), plus driver, monitor and mouse tips.

## Ping & network

Zero ping isn't possible: ping is the time data takes to reach the game's server and back, and most of it is distance and the internet provider. **Test my connection** pings your router and a nearby internet server (Cloudflare's 1.1.1.1) 20 times each and reads how you're connected (cable or Wi-Fi, Wi-Fi band and signal, VPN). It tells you which part is adding delay: Wi-Fi, a 2.4 GHz network, a weak signal, lost packets, spikes from downloads, a VPN, or a slow internet line. It also shows how to pick the nearest server in each game. It only measures and changes nothing. "Ping booster" registry tweaks (Nagle, network throttling) are deliberately not included: they don't lower ping to game servers on modern Windows.

## Startup apps

The Tweaks page lists everything that starts with Windows (the Run registry keys and the Startup folders). Ticking an app and pressing Apply sets the same "disabled" flag Task Manager's Startup tab uses (`…\Explorer\StartupApproved`), so nothing is deleted and Undo (or Task Manager) switches it back on. Security software and Riot Vanguard are shown but locked.

## Target FPS & tips

Pick CS2, VALORANT, Fortnite, Apex Legends or Overwatch 2 and a target (it defaults to your screen's refresh rate), or **Unlimited** to switch every FPS limit off. FrameBoost shows the in-game settings to use (speed-first or balanced, depending on the target and how strong your graphics card is), how to cap FPS in that game (just under your refresh rate, for G-SYNC/FreeSync), what to try next if you're still short, and the matching NVIDIA, AMD or Intel driver settings.

For the other games it only recommends. It never predicts an FPS number; measure the result with the Benchmark.

### Fortnite: apply the settings for you

**One-click setup:** on the Fortnite tips, **Set up Fortnite for 240 FPS** (or whatever target you picked) does everything FrameBoost can in one go: the settings file changes below plus the input-lag tweaks. It lists every change and asks first, and all of it can be undone. A checklist underneath covers what only you can change (NVIDIA Reflex, NVIDIA Control Panel limits, XMP, Show FPS).

On the Fortnite tips, **Apply to Fortnite** writes the settings into `%LOCALAPPDATA%\FortniteGame\Saved\Config\WindowsClient\GameUserSettings.ini` (or a file you pick with **Choose file…**). It shows every change (*now → after*) and asks first.

- That's your own settings file, the same one Fortnite's Settings menu saves. FrameBoost doesn't touch Fortnite's program files, so Easy Anti-Cheat isn't involved.
- Fortnite must be closed (it rewrites the file when it exits). FrameBoost checks.
- Only settings already in the file are changed; nothing is added, and everything else (resolution, keybinds, other sections) stays exactly as it was.
- Changed: view distance (kept at Far), shadows, global illumination, reflections, anti-aliasing, post processing, effects, foliage, shading, textures, V-Sync, motion blur, frame rate limit, and, for speed-first settings, Rendering Mode → Performance (`PreferredRHI=dx11`, `PreferredFeatureLevel=es31`, only if both lines are in your file). DLSS, Nanite and NVIDIA Reflex stay in-game choices.
- The original value of each changed setting goes into `backup.json`. **Undo Fortnite changes** (or Undo all) puts back just those, so anything you changed in Fortnite since is kept.

**Same settings on your other PCs:** **Save profile for other PCs…** writes a small `FrameBoost-Fortnite-profile.json` with those settings. Copy it to the other PC (USB stick, cloud drive, Discord), open FrameBoost there, and press **Load a profile…**. It's applied the same way: preview, Fortnite closed check, backup, Undo.

FrameBoost itself keeps itself up to date on every PC through auto-update (below), as long as that PC has build 8 or newer.

## Auto-update

When FrameBoost opens (and when you press **Check for updates**) it reads `version.json` from the [latest release](https://github.com/ybnsquishy-max/Food/releases/tag/frameboost-latest). If there's a newer build it **asks first**. If you say yes, it downloads the new `FrameBoost.exe`, checks its SHA256 against `version.json` (and throws it away if they differ), renames the running copy to `FrameBoost.old.exe`, puts the new one in its place (rolling back if anything fails), and restarts. Turn the start-up check off with the **Check on start** switch. The checksum protects against broken or altered downloads in transit; since it comes from the same release, it isn't a code signature.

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
| `frameboost/launcher.py` | Game launcher |
| `frameboost/startup.py` | Startup apps |
| `frameboost/tips.py` | Target FPS plans and driver tips |
| `frameboost/network.py` | Ping & network test |
| `frameboost/fortnite.py` | Fortnite settings file and profiles |
| `frameboost/updater.py` | Auto-update |

## Tests

```powershell
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest tests -q
```

The tests cover the backup and restore logic in detail: every registry value type, values that didn't exist, keys FrameBoost created, re-applying without losing the original, failed undo being retryable, a damaged backup file never being overwritten, Undo after a restart, power plans that had to be created, rolling back a half-applied tweak, and restore-point refusals. They run anywhere (no Windows needed) using the in-memory stand-ins.

## Good to know

- If you sign in with a standard (non-admin) account and type an admin's password at the UAC prompt, Windows runs FrameBoost as that admin. Per-user settings like Game Mode then apply to the admin's profile, not yours. Use FrameBoost from an account that's an administrator.
