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
| My PC dashboard: what limits this PC's FPS, how many of the tweaks picked for it are in place, and what actually helps (RAM, chipset driver, upgrades) | ✅ |
| PC specs: processor, graphics card and its memory, RAM sticks and their rated speed, motherboard and BIOS, drives and free space, screens, Windows, network | ✅ |
| 58 tweaks in 7 categories, each with a one-line description, a risk level and an honest "what you'll notice" label | ✅ |
| Clean system: measure and delete temp files, crash dumps, error reports, old logs, caches, Recycle Bin, Delivery Optimization cache | ✅ |
| Lowest lag mode: one click applies every delay and network tweak, the screen's full refresh rate (with a 15-second keep-or-switch-back check) and Fortnite's competitive settings, then tests your ping and lists what only you can do | ✅ |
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

### The other 50 tweaks

Each one sets plain Windows settings (the same ones in the Settings app, Group Policy or Explorer options). Before a value is changed its original is saved, and Undo puts it back exactly, or deletes it if it wasn't there. Tweaks that only apply to Windows 10 or 11, or need an app (Chrome) that isn't installed, are greyed out.

**Performance**

| Tweak | What it's for | What changes |
|---|---|---|
| **Turn off power throttling** (safe) | Stops Windows slowing down background apps (Discord, OBS, music) to save power. | `HKLM\SYSTEM\CurrentControlSet\Control\Power\PowerThrottling\PowerThrottlingOff` = 1 |
| **Turn off transparency effects** (safe) | Solid taskbar and Start menu instead of see-through blur. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize\EnableTransparency` = 0 |
| **Faster menus** (safe) | Menus open after 0.1 s instead of 0.4 s. | `HKCU\Control Panel\Desktop\MenuShowDelay` = '100' |

**Gaming**

| Tweak | What it's for | What changes |
|---|---|---|
| **Variable refresh rate for windowed games** (safe) | Lets G-SYNC/FreeSync work in borderless games that don't support it themselves. | Adds `VRROptimizeEnable=1;` to `DirectXUserGlobalSettings` (other settings in that value are kept) |
| **Turn off Game Bar tips** (safe) | No Game Bar tip pop-up when a game starts. | `HKCU\Software\Microsoft\GameBar\ShowStartupPanel` = 0 |
| **Controller Xbox button doesn't open Game Bar** (safe) | Pressing the Xbox button on a controller no longer opens Game Bar mid-game. | `HKCU\Software\Microsoft\GameBar\UseNexusForGameBarEnabled` = 0 |
| **Turn off pop-up notifications** (safe) | No notification banners popping up over your game. | `HKCU\Software\Microsoft\Windows\CurrentVersion\PushNotifications\ToastEnabled` = 0 |

**Input**

| Tweak | What it's for | What changes |
|---|---|---|
| **Turn off the Sticky Keys shortcut** (safe) | Pressing Shift 5 times no longer pops up Sticky Keys and kicks you out of the game. | `HKCU\Control Panel\Accessibility\StickyKeys\Flags` = '506' |
| **Turn off the Filter Keys shortcut** (safe) | Holding right Shift for 8 seconds no longer turns on Filter Keys. | `HKCU\Control Panel\Accessibility\Keyboard Response\Flags` = '122' |
| **Turn off the Toggle Keys shortcut** (safe) | Holding Num Lock for 5 seconds no longer turns on Toggle Keys. | `HKCU\Control Panel\Accessibility\ToggleKeys\Flags` = '58' |
| **Turn off the Narrator shortcut** (safe) | Win+Ctrl+Enter no longer starts Narrator by accident. | `HKCU\Software\Microsoft\Narrator\NoRoam\WinEnterLaunchEnabled` = 0 |
| **Turn off the keyboard-layout hotkeys** (safe) | Alt+Shift / Ctrl+Shift no longer switch keyboard language mid-game. | `HKCU\Keyboard Layout\Toggle\Hotkey` = '3'<br>`HKCU\Keyboard Layout\Toggle\Language Hotkey` = '3'<br>`HKCU\Keyboard Layout\Toggle\Layout Hotkey` = '3' |
| **Fastest key repeat** (safe) | Held keys start repeating sooner and repeat at full speed. | `HKCU\Control Panel\Keyboard\KeyboardDelay` = '0'<br>`HKCU\Control Panel\Keyboard\KeyboardSpeed` = '31' |

**Background**

| Tweak | What it's for | What changes |
|---|---|---|
| **Stop apps running in the background** (safe) | Store apps can't keep running in the background when you're not using them. | `HKCU\Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications\GlobalUserDisabled` = 1 |
| **Stop Microsoft Edge running in the background** (safe) | Edge fully closes when you close it, instead of staying loaded. | `HKLM\SOFTWARE\Policies\Microsoft\Edge\StartupBoostEnabled` = 0<br>`HKLM\SOFTWARE\Policies\Microsoft\Edge\BackgroundModeEnabled` = 0 |
| **Stop Google Chrome running in the background** (safe) | Chrome fully closes when you close it. | `HKLM\SOFTWARE\Policies\Google\Chrome\BackgroundModeEnabled` = 0 |
| **Don't auto-update Store apps** (safe) | Microsoft Store apps stop downloading updates in the background mid-game. | `HKLM\SOFTWARE\Policies\Microsoft\WindowsStore\AutoDownload` = 2 |
| **Don't upload updates to other PCs** (safe) | Your PC stops sharing Windows updates with strangers' PCs over the internet. | `HKLM\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization\DODownloadMode` = 0 |
| **Turn off Widgets** (safe) | Removes the news/weather Widgets board and its background updates. | `HKLM\SOFTWARE\Policies\Microsoft\Dsh\AllowNewsAndInterests` = 0 |
| **Turn off News and interests** (safe) | Removes the weather/news button from the Windows 10 taskbar. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Feeds\ShellFeedsTaskbarViewMode` = 2 |
| **Turn off Copilot in Windows** (safe) | Hides the built-in Windows Copilot sidebar. | `HKCU\Software\Policies\Microsoft\Windows\WindowsCopilot\TurnOffWindowsCopilot` = 1 |
| **No web results in Start search** (safe) | Start menu search only searches your PC, not Bing. | `HKCU\Software\Policies\Microsoft\Windows\Explorer\DisableSearchBoxSuggestions` = 1 |
| **Turn off search highlights** (safe) | No daily pictures and trending topics in the search box. | `HKCU\Software\Microsoft\Windows\CurrentVersion\SearchSettings\IsDynamicSearchBoxEnabled` = 0 |
| **Turn off Windows tips** (safe) | No "tips, tricks and suggestions" notifications. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-338389Enabled` = 0 |
| **No suggestions in the Settings app** (safe) | Settings stops showing suggested content and offers. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-338393Enabled` = 0<br>`HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-353694Enabled` = 0<br>`HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-353696Enabled` = 0 |
| **No app suggestions in Start** (safe) | Start menu stops suggesting apps to install. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SystemPaneSuggestionsEnabled` = 0<br>`HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-338388Enabled` = 0 |
| **Stop Windows installing promoted apps** (safe) | Windows stops quietly installing suggested apps and games. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SilentInstalledAppsEnabled` = 0 |
| **No tips on the lock screen** (safe) | No fun facts, tips and ads on the lock screen. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\RotatingLockScreenOverlayEnabled` = 0<br>`HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-338387Enabled` = 0 |
| **No "welcome" screens after updates** (safe) | Skips the full-screen "what's new" page after Windows updates. | `HKCU\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager\SubscribedContent-310093Enabled` = 0 |
| **No "finish setting up your device" nag** (safe) | Stops the full-screen reminders to set up OneDrive, Microsoft 365 and more. | `HKCU\Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement\ScoobeSystemSettingEnabled` = 0 |
| **No OneDrive ads in File Explorer** (safe) | File Explorer stops showing OneDrive and Microsoft 365 offers. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\ShowSyncProviderNotifications` = 0 |
| **No recommendations in Start** (safe) | Start stops recommending tips, shortcuts and new apps. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\Start_IrisRecommendations` = 0 |

**Privacy**

| Tweak | What it's for | What changes |
|---|---|---|
| **Turn off the advertising ID** (safe) | Apps can't use an ID to show you personalised ads. | `HKCU\Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo\Enabled` = 0 |
| **Turn off tailored experiences** (safe) | Microsoft stops using your diagnostic data for tips and ads. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Privacy\TailoredExperiencesWithDiagnosticDataEnabled` = 0 |
| **Send only required diagnostic data** (safe) | Windows sends Microsoft only the required diagnostic data, not the optional extras. | `HKLM\SOFTWARE\Policies\Microsoft\Windows\DataCollection\AllowTelemetry` = 1 |
| **Turn off activity history** (safe) | Windows stops recording which apps and files you use. | `HKLM\SOFTWARE\Policies\Microsoft\Windows\System\PublishUserActivities` = 0<br>`HKLM\SOFTWARE\Policies\Microsoft\Windows\System\UploadUserActivities` = 0 |
| **No feedback requests** (safe) | Windows stops asking you to rate it. | `HKCU\Software\Microsoft\Siuf\Rules\NumberOfSIUFInPeriod` = 0 |
| **Turn off typing personalisation** (safe) | Windows stops collecting what you type and write to build a dictionary. | `HKCU\Software\Microsoft\InputPersonalization\RestrictImplicitInkCollection` = 1<br>`HKCU\Software\Microsoft\InputPersonalization\RestrictImplicitTextCollection` = 1<br>`HKCU\Software\Microsoft\InputPersonalization\TrainedDataStore\HarvestContacts` = 0 |
| **Turn off online speech recognition** (safe) | Your voice isn't sent to Microsoft for recognition. | `HKCU\Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy\HasAccepted` = 0 |
| **Don't track app launches** (safe) | Start and search stop ranking apps by how often you open them. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\Start_TrackProgs` = 0 |
| **Don't show recent files in Start and jump lists** (safe) | Start and taskbar jump lists stop listing files you opened recently. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\Start_TrackDocs` = 0 |
| **Turn off Remote Assistance** (safe) | Nobody can be invited to see and control this PC through Remote Assistance. | `HKLM\SYSTEM\CurrentControlSet\Control\Remote Assistance\fAllowToGetHelp` = 0 |

**Windows**

| Tweak | What it's for | What changes |
|---|---|---|
| **Show file extensions** (safe) | See the real file type (game.exe vs game.exe.txt), also safer. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\HideFileExt` = 0 |
| **Open File Explorer to This PC** (safe) | File Explorer opens on your drives instead of Home/Quick access. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\LaunchTo` = 1 |
| **Add "End task" to the taskbar** (safe) | Right-click a frozen game on the taskbar to close it instantly. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\TaskbarDeveloperSettings\TaskbarEndTask` = 1 |
| **Turn off title bar window shake** (safe) | Shaking a window no longer minimises every other window. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced\DisallowShaking` = 1 |
| **Turn off AutoPlay** (safe) | Nothing opens by itself when you plug in a USB stick or phone. | `HKCU\Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers\DisableAutoplay` = 1 |
| **Faster hover pop-ups** (safe) | Tooltips and taskbar previews appear sooner when you hover. | `HKCU\Control Panel\Mouse\MouseHoverTime` = '100' |

**Cleanup**

| Tweak | What it's for | What changes |
|---|---|---|
| **Turn on Storage Sense** (safe) | Windows empties temp files and the old Recycle Bin by itself when space runs low. | `HKCU\Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy\01` = 1 |
| **Turn off hibernation** (safe) | Deletes the hibernation file, which is as big as your RAM (16 GB on 16 GB PCs). | `HKLM\SYSTEM\CurrentControlSet\Control\Power\HibernateEnabled` = 0<br>runs `powercfg /hibernate off` (Undo runs `/hibernate on`) |


Deliberately **not** included: "network throttling", Nagle, CPU priority/"Win32PrioritySeparation", timer-resolution and similar registry tricks found in many optimizers. They have no measurable benefit on modern Windows, and some interfere with anti-cheat.

## My PC, PC specs and Clean system

- **My PC** reads this PC and says plainly what limits its frame rate. On a Ryzen 5 2600 with an RTX 2070, for example, the graphics card is much faster than the processor, so in fast competitive games the processor is the limit: it recommends the tweaks that take work off the CPU, the AMD chipset driver, faster RAM with XMP, and (the biggest step) a Ryzen 5000 processor on the same AM4 board.
- **PC specs** shows exact hardware: model, generation, cores, cache and socket; graphics card, its memory and driver; each RAM stick with its part number (from which the rated speed is worked out, so FrameBoost can tell for sure if XMP/EXPO is off); motherboard and BIOS; drives and free space; screens; Windows version; network adapters. **Copy specs** puts it all on the clipboard.
- **Clean system** measures first and shows the size of each place, then deletes only what you tick. It only looks in known junk folders (temp files older than a day, thumbnail cache, crash dumps, error reports, game/launcher logs, browser and shader caches, Recycle Bin, Delivery Optimization cache), never follows links, skips files in use, and won't clean a browser's cache while that browser is open. It frees disk space; it doesn't raise FPS by itself.

## Lowest lag mode

Zero ping and zero delay aren't physically possible, so FrameBoost never claims them. **Make it happen** does every change a program can safely make, in one go, after showing the full list:

- the input-lag tweaks (High performance power plan, Game Mode, Game Bar recording off, optimizations for windowed games, mouse acceleration off);
- **your screen's full refresh rate**: switches the main screen to the highest rate Windows lists for it at its current resolution (for example 60 Hz to 144 Hz), the same way Settings > Display does. You're asked to keep it; with no answer in 15 seconds it switches back. Undo puts the old rate back;
- network quiet: Windows stops uploading updates to other PCs, Store apps stop auto-updating, Edge/Chrome stop running in the background;
- Fortnite's competitive settings (your FPS limit is left as it is);
- then a ping test, with the steps only you can do (cable instead of Wi-Fi, NVIDIA Reflex On + Boost, the nearest Matchmaking Region, pausing downloads, 1000 Hz mouse polling).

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
| `frameboost/more_tweaks.py` | The other 50 tweaks (registry settings by category) |
| `frameboost/pcprofile.py` | Works out what limits this PC and which tweaks and advice fit it |
| `frameboost/cleaner.py` | Clean system (measure and delete junk files) |
| `frameboost/lowlag.py` | Lowest lag mode and the refresh-rate tweak |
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
