"""The rest of FrameBoost's tweaks: small, safe, reversible Windows settings.

Every one is an ordinary setting Windows (or the app's own policy) supports, written to the registry with a backup first,
so Undo puts it back exactly. None of them touch Windows Defender, Windows Update, CPU security mitigations, services,
drivers or anything anti-cheat checks.

Most of these don't raise FPS by themselves, and each says so: `effect` is what you'll actually notice (fewer pop-ups
over your game, less background activity, no Sticky Keys box when you spam Shift, more disk space...).
"""
from __future__ import annotations

from typing import Any, Callable

from .system import RegValue, windows_build
from .tweaks import DxGlobalSettingTweak, RegistryTweak, RegSetting, Risk, TweakContext

CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"

Setting = tuple  # (hive, path, name, value, default) - the type is REG_SZ for str values, REG_DWORD for int


def _build_at_least(n: int, text: str) -> Callable[[TweakContext], str | None]:
    def check(ctx: TweakContext) -> str | None:
        b = windows_build(ctx.registry)
        return None if b is None or b >= n else text
    return check


def _build_below(n: int, text: str) -> Callable[[TweakContext], str | None]:
    def check(ctx: TweakContext) -> str | None:
        b = windows_build(ctx.registry)
        return None if b is None or b < n else text
    return check


WIN11 = _build_at_least(22000, "Windows 11 only")


def _widgets_button_hidden(ctx: TweakContext) -> str | None:
    """Settings > Personalization > Taskbar > Widgets: Off (Explorer's own TaskbarDa value; FrameBoost only reads it)."""
    v = ctx.registry.read("HKCU", ADV, "TaskbarDa")
    if v is not None and v.value == 0:
        return ("You've turned the Widgets button off in Settings, which is all Windows allows on this PC. "
                "Widgets stays closed unless you open it, so there's nothing more to do.")
    return None
WIN10 = _build_below(22000, "Windows 10 only (Windows 11 has a different setting for this)")
WIN11.version_only = WIN10.version_only = True       # type: ignore[attr-defined]  # hidden on the other Windows


class SimpleTweak(RegistryTweak):
    def __init__(self, id: str, name: str, category: str, brief: str, detail: str, effect: str, settings: list[Setting],
                 risk: Risk = "safe", note: str = "", available: Callable[[TweakContext], str | None] | None = None,
                 on: str = "Done", off: str = "Windows default", hint: str = "",
                 by_hand: Callable[[TweakContext], str | None] | None = None) -> None:
        self.id, self.name, self.category, self.brief, self.effect = id, name, category, brief, effect
        self.what_it_does, self.risk, self.note = detail, risk, note
        self.settings = tuple(RegSetting(h, p, n, RegValue(v, "REG_SZ" if isinstance(v, str) else "REG_DWORD"), d)
                              for h, p, n, v, d in settings)
        self._available, self._on, self._off, self.manual_hint, self._by_hand = available, on, off, hint, by_hand

    def available(self, ctx: TweakContext) -> str | None:
        return (self._available(ctx) if self._available else None) or self.blocked(ctx)

    def done_by_hand(self, ctx: TweakContext, locked: bool = False) -> str | None:
        if not self._by_hand or not (locked or self.blocked(ctx)):
            return None
        try:
            return self._by_hand(ctx)
        except Exception:
            return None

    def describe_state(self, applied: bool) -> str:
        return self._on if applied else self._off

    def other_windows(self, ctx: TweakContext) -> bool:
        return bool(self._available and getattr(self._available, "version_only", False) and self._available(ctx))


class VrrTweak(DxGlobalSettingTweak):
    id = "vrr_windowed"
    name = "Variable refresh rate for windowed games"
    category = "Gaming"
    brief = "Lets G-SYNC/FreeSync work in borderless games that don't support it themselves."
    effect = "Smoother, no tearing"
    what_it_does = ("Turns on Windows' \"Variable refresh rate\" graphics setting, so DirectX 11 games in borderless/windowed mode can "
                    "use your G-SYNC or FreeSync screen too. Only does something if your monitor supports variable refresh rate.")
    KEY = "VRROptimizeEnable"
    MIN_BUILD = 18362
    BUILD_TEXT = "needs Windows 10 version 1903 or newer"


class HibernateTweak(RegistryTweak):
    """Uses Windows' own `powercfg /hibernate off`, which deletes hiberfil.sys. Undo runs `powercfg /hibernate on`."""
    id = "hibernate_off"
    name = "Turn off hibernation"
    category = "Cleanup"
    brief = "Deletes the hibernation file, which is as big as your RAM (16 GB on 16 GB PCs)."
    effect = "Disk space"
    what_it_does = ("Runs Windows' own \"powercfg /hibernate off\", freeing the space of hiberfil.sys on your C: drive. You lose the "
                    "Hibernate option and Fast Startup (shutdown and start-up both still work; a cold start takes a few seconds "
                    "longer). Sleep still works. Laptops that rely on hibernating to save battery should keep it.")
    risk: Risk = "safe"
    settings = (RegSetting("HKLM", r"SYSTEM\CurrentControlSet\Control\Power", "HibernateEnabled", RegValue(0, "REG_DWORD")),)

    def available(self, ctx: TweakContext) -> str | None:
        if ctx.registry.read(*self._where()) is None:
            return "hibernation isn't supported on this PC"
        return self.blocked(ctx)

    def _where(self) -> tuple[str, str, str]:
        s = self.settings[0]
        return s.hive, s.path, s.name

    def describe_state(self, applied: bool) -> str:
        return "Hibernation off" if applied else "Hibernation on"

    def apply(self, ctx: TweakContext, option: str | None = None) -> str:
        cur = ctx.registry.read(*self._where())
        if cur is not None and cur.value == 0:
            return "Already off, nothing changed."
        ctx.backup.snapshot_registry(self.id, *self._where())
        res = ctx.runner.run(["powercfg", "/hibernate", "off"])
        if not res.ok:
            raise RuntimeError(f"powercfg /hibernate off failed: {res.stderr.strip() or res.stdout.strip()}")
        ctx.registry.write(*self._where(), RegValue(0, "REG_DWORD"))     # what powercfg sets; also for the demo PC
        ctx.log.info("APPLY   %s: powercfg /hibernate off", self.id)
        return "Hibernation turned off; hiberfil.sys was deleted."

    def after_undo(self, ctx: TweakContext) -> None:
        cur = ctx.registry.read(*self._where())
        if cur is not None and cur.value == 1:
            ctx.runner.run(["powercfg", "/hibernate", "on"])
            ctx.log.info("UNDO    %s: powercfg /hibernate on", self.id)


def _chrome_installed(ctx: TweakContext) -> str | None:
    found = ctx.registry.key_exists("HKCU", r"Software\Google\Chrome") or ctx.registry.key_exists("HKLM", r"SOFTWARE\Google\Chrome") \
        or ctx.registry.key_exists("HKLM", r"SOFTWARE\WOW6432Node\Google\Chrome")
    return None if found else "Google Chrome isn't installed"


S = SimpleTweak
MORE_TWEAKS: list[Any] = [
    # ------------------------------------------------------------------ Performance
    S("power_throttling", "Turn off power throttling", "Performance",
      "Stops Windows slowing down background apps (Discord, OBS, music) to save power.",
      "Windows deliberately slows apps it thinks are in the background. On a desktop that saves almost nothing, and it can make "
      "Discord calls, OBS recordings and music stutter while you game. Your game itself is in the foreground and never throttled.",
      "Smoother background apps",
      [("HKLM", r"SYSTEM\CurrentControlSet\Control\Power\PowerThrottling", "PowerThrottlingOff", 1, 0)], on="Off", off="On"),
    S("transparency_off", "Turn off transparency effects", "Performance",
      "Solid taskbar and Start menu instead of see-through blur.",
      "Turns off the blurred, see-through look of the taskbar, Start menu and Settings. Saves a little GPU work on the desktop; "
      "no difference inside full-screen games.", "Snappier Windows",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize", "EnableTransparency", 0, 1)], on="Off", off="On"),
    S("menu_delay", "Faster menus", "Performance",
      "Menus open after 0.1 s instead of 0.4 s.",
      "Sets how long Windows waits before opening sub-menus (MenuShowDelay) from 400 ms to 100 ms. Windows feels quicker.",
      "Snappier Windows",
      [("HKCU", r"Control Panel\Desktop", "MenuShowDelay", "100", "400")], note="Takes effect after you sign out",
      on="100 ms", off="400 ms"),
    # ------------------------------------------------------------------ Gaming
    VrrTweak(),
    S("gamebar_tips", "Turn off Game Bar tips", "Gaming",
      "No Game Bar tip pop-up when a game starts.",
      "Stops Xbox Game Bar showing its \"Press Win+G\" tips panel when a game starts.", "Fewer pop-ups",
      [("HKCU", r"Software\Microsoft\GameBar", "ShowStartupPanel", 0, 1)], on="Off", off="On"),
    S("gamebar_controller", "Controller Xbox button doesn't open Game Bar", "Gaming",
      "Pressing the Xbox button on a controller no longer opens Game Bar mid-game.",
      "Turns off \"Open Xbox Game Bar using this button on a controller\". Win+G still opens it.", "Fewer interruptions",
      [("HKCU", r"Software\Microsoft\GameBar", "UseNexusForGameBarEnabled", 0, 1)], on="Off", off="On"),
    S("notifications_off", "Turn off pop-up notifications", "Gaming",
      "No notification banners popping up over your game.",
      "Turns off notification banners (toasts) for all apps. They still collect in the notification centre. Note: this also "
      "silences banners for alarms, calls and messages until you undo it.", "Fewer interruptions",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\PushNotifications", "ToastEnabled", 0, 1)], on="Off", off="On"),
    # ------------------------------------------------------------------ Input
    S("sticky_keys", "Turn off the Sticky Keys shortcut", "Input",
      "Pressing Shift 5 times no longer pops up Sticky Keys and kicks you out of the game.",
      "Only switches off the shortcut (Shift ×5). Sticky Keys itself still works if you turn it on in Settings.",
      "Fewer interruptions",
      [("HKCU", r"Control Panel\Accessibility\StickyKeys", "Flags", "506", "510")], on="Shortcut off", off="Shortcut on"),
    S("filter_keys", "Turn off the Filter Keys shortcut", "Input",
      "Holding right Shift for 8 seconds no longer turns on Filter Keys.",
      "Only switches off the shortcut. Filter Keys itself can still be turned on in Settings.", "Fewer interruptions",
      [("HKCU", r"Control Panel\Accessibility\Keyboard Response", "Flags", "122", "126")], on="Shortcut off", off="Shortcut on"),
    S("toggle_keys", "Turn off the Toggle Keys shortcut", "Input",
      "Holding Num Lock for 5 seconds no longer turns on Toggle Keys.",
      "Only switches off the shortcut. Toggle Keys itself can still be turned on in Settings.", "Fewer interruptions",
      [("HKCU", r"Control Panel\Accessibility\ToggleKeys", "Flags", "58", "62")], on="Shortcut off", off="Shortcut on"),
    S("narrator_shortcut", "Turn off the Narrator shortcut", "Input",
      "Win+Ctrl+Enter no longer starts Narrator by accident.",
      "Only switches off the keyboard shortcut. Narrator can still be started from Settings.", "Fewer interruptions",
      [("HKCU", r"Software\Microsoft\Narrator\NoRoam", "WinEnterLaunchEnabled", 0, 1)], on="Shortcut off", off="Shortcut on"),
    S("language_hotkey", "Turn off the keyboard-layout hotkeys", "Input",
      "Alt+Shift / Ctrl+Shift no longer switch keyboard language mid-game.",
      "If you have more than one keyboard language, Alt+Shift and Ctrl+Shift (common in games) switch layouts by accident. "
      "This removes those hotkeys; Win+Space still switches.", "Fewer interruptions",
      [("HKCU", r"Keyboard Layout\Toggle", "Hotkey", "3", "1"), ("HKCU", r"Keyboard Layout\Toggle", "Language Hotkey", "3", "1"),
       ("HKCU", r"Keyboard Layout\Toggle", "Layout Hotkey", "3", "2")], note="Takes effect after you sign out", on="Off", off="On"),
    S("keyboard_repeat", "Fastest key repeat", "Input",
      "Held keys start repeating sooner and repeat at full speed.",
      "Sets the keyboard repeat delay to the shortest and the repeat rate to the fastest (the two sliders in Control Panel → "
      "Keyboard). Doesn't affect how games read held keys.", "Snappier typing",
      [("HKCU", r"Control Panel\Keyboard", "KeyboardDelay", "0", "1"), ("HKCU", r"Control Panel\Keyboard", "KeyboardSpeed", "31", "31")],
      note="Takes effect after you sign out", on="Fastest", off="Default"),
    # ------------------------------------------------------------------ Background & ads
    S("background_apps", "Stop apps running in the background", "Background",
      "Store apps can't keep running in the background when you're not using them.",
      "The Windows 10 \"Let apps run in the background\" switch. Saves a little CPU and memory; apps you open work normally, "
      "but some (Mail, Phone Link) won't notify you while closed.", "Less background activity",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\BackgroundAccessApplications", "GlobalUserDisabled", 1, 0)],
      available=WIN10, on="Off", off="Allowed"),
    S("background_apps_11", "Stop apps running in the background", "Background",
      "Store apps can't keep running in the background when you're not using them.",
      "Windows 11 took away the single \"Let apps run in the background\" switch, so this uses Windows' own policy for it "
      "(\"Let Windows apps run in the background: Force Deny\"). Saves a little CPU, memory and internet. Apps you open work "
      "normally, but Store apps such as Phone Link or WhatsApp may not notify you while they're closed. Programs you install "
      "yourself, like Steam, Discord or Chrome, aren't affected.", "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\AppPrivacy", "LetAppsRunInBackground", 2, None)],
      available=WIN11, on="Off", off="Allowed",
      note="While it's on, Windows Settings may say some settings are managed by your organization: that's this policy."),
    S("edge_background", "Stop Microsoft Edge running in the background", "Background",
      "Edge fully closes when you close it, instead of staying loaded.",
      "Turns off Edge's \"Startup boost\" and \"Continue running background extensions and apps when Edge is closed\" "
      "(Edge's own policies). Frees memory and CPU while gaming; Edge opens a moment slower.", "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Edge", "StartupBoostEnabled", 0, 1),
       ("HKLM", r"SOFTWARE\Policies\Microsoft\Edge", "BackgroundModeEnabled", 0, 1)], on="Off", off="On"),
    S("chrome_background", "Stop Google Chrome running in the background", "Background",
      "Chrome fully closes when you close it.",
      "Turns off Chrome's \"Continue running background apps when Chrome is closed\" (Chrome's own policy).",
      "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Google\Chrome", "BackgroundModeEnabled", 0, 1)], available=_chrome_installed, on="Off", off="On"),
    S("store_autoupdate", "Don't auto-update Store apps", "Background",
      "Microsoft Store apps stop downloading updates in the background mid-game.",
      "Store apps (not Windows itself: Windows Update is untouched) update only when you open the Store and press Update.",
      "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\WindowsStore", "AutoDownload", 2, 4)], on="Manual", off="Automatic"),
    S("delivery_optimization", "Don't upload updates to other PCs", "Background",
      "Your PC stops sharing Windows updates with strangers' PCs over the internet.",
      "Windows Update still works exactly as before; your PC just downloads updates from Microsoft only and stops using your "
      "upload bandwidth to send them to other PCs (Delivery Optimization). Keeps your upload free for games.",
      "Steadier ping",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization", "DODownloadMode", 0, None)],
      on="Microsoft only", off="Shares with other PCs"),
    S("widgets_off", "Turn off Widgets", "Background",
      "Removes the news/weather Widgets board (Windows 11's News and interests) and its background updates.",
      "Turns off Windows 11's Widgets (the news and weather board) with its official policy.", "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Dsh", "AllowNewsAndInterests", 0, 1)], available=WIN11, on="Off", off="On",
      hint="You can still hide the Widgets button yourself: Settings > Personalization > Taskbar > Widgets: Off",
      by_hand=_widgets_button_hidden),
    S("news_interests", "Turn off News and interests", "Background",
      "Removes the weather/news button from the Windows 10 taskbar.",
      "Hides Windows 10's \"News and interests\" taskbar feed so it stops loading news in the background.",
      "Less background activity",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Feeds", "ShellFeedsTaskbarViewMode", 2, 0)], available=WIN10,
      on="Off", off="On"),
    S("copilot_off", "Turn off Copilot in Windows", "Background",
      "Hides the built-in Windows Copilot sidebar.",
      "Uses Windows' policy to turn off the Copilot sidebar. (A separately installed Copilot app isn't affected.)",
      "Less background activity",
      [("HKCU", r"Software\Policies\Microsoft\Windows\WindowsCopilot", "TurnOffWindowsCopilot", 1, 0)], on="Off", off="On"),
    S("search_web", "No web results in Start search", "Background",
      "Start menu search only searches your PC, not Bing.",
      "Turns off Bing web suggestions in the Start menu search box. Searching is faster and doesn't send your typing online.",
      "Faster search",
      [("HKCU", r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions", 1, 0)],
      note="Takes effect after you sign out", on="PC only", off="PC + web"),
    S("search_highlights", "Turn off search highlights", "Background",
      "No daily pictures and trending topics in the search box.",
      "Turns off \"Show search highlights\" in Windows search.", "Fewer distractions",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\SearchSettings", "IsDynamicSearchBoxEnabled", 0, 1)], on="Off", off="On"),
    S("tips_off", "Turn off Windows tips", "Background",
      "No \"tips, tricks and suggestions\" notifications.",
      "Turns off \"Get tips and suggestions when using Windows\".", "Fewer pop-ups",
      [("HKCU", CDM, "SubscribedContent-338389Enabled", 0, 1)], on="Off", off="On"),
    S("settings_suggestions", "No suggestions in the Settings app", "Background",
      "Settings stops showing suggested content and offers.",
      "Turns off \"Show me suggested content in the Settings app\" and Settings notifications.", "Fewer distractions",
      [("HKCU", CDM, "SubscribedContent-338393Enabled", 0, 1), ("HKCU", CDM, "SubscribedContent-353694Enabled", 0, 1),
       ("HKCU", CDM, "SubscribedContent-353696Enabled", 0, 1)], on="Off", off="On"),
    S("start_suggestions", "No app suggestions in Start", "Background",
      "Start menu stops suggesting apps to install.",
      "Turns off \"Show suggestions occasionally in Start\".", "Fewer distractions",
      [("HKCU", CDM, "SystemPaneSuggestionsEnabled", 0, 1), ("HKCU", CDM, "SubscribedContent-338388Enabled", 0, 1)],
      on="Off", off="On"),
    S("silent_apps", "Stop Windows installing promoted apps", "Background",
      "Windows stops quietly installing suggested apps and games.",
      "Turns off the setting that lets Windows install promoted apps (like Candy Crush) by itself. Already installed apps stay.",
      "Less background activity",
      [("HKCU", CDM, "SilentInstalledAppsEnabled", 0, 1)], on="Off", off="On"),
    S("lockscreen_tips", "No tips on the lock screen", "Background",
      "No fun facts, tips and ads on the lock screen.",
      "Turns off \"Get fun facts, tips, tricks and more on your lock screen\".", "Fewer distractions",
      [("HKCU", CDM, "RotatingLockScreenOverlayEnabled", 0, 1), ("HKCU", CDM, "SubscribedContent-338387Enabled", 0, 1)],
      on="Off", off="On"),
    S("welcome_experience", "No \"welcome\" screens after updates", "Background",
      "Skips the full-screen \"what's new\" page after Windows updates.",
      "Turns off \"Show me the Windows welcome experience after updates\".", "Fewer interruptions",
      [("HKCU", CDM, "SubscribedContent-310093Enabled", 0, 1)], on="Off", off="On"),
    S("finish_setup_nag", "No \"finish setting up your device\" nag", "Background",
      "Stops the full-screen reminders to set up OneDrive, Microsoft 365 and more.",
      "Turns off \"Suggest ways to get the most out of Windows and finish setting up this device\".", "Fewer interruptions",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement", "ScoobeSystemSettingEnabled", 0, 1)],
      on="Off", off="On"),
    S("sync_ads", "No OneDrive ads in File Explorer", "Background",
      "File Explorer stops showing OneDrive and Microsoft 365 offers.",
      "Turns off \"Show sync provider notifications\" in File Explorer.", "Fewer distractions",
      [("HKCU", ADV, "ShowSyncProviderNotifications", 0, 1)], note="Takes effect after you sign out", on="Off", off="On"),
    S("start_recommendations", "No recommendations in Start", "Background",
      "Start stops recommending tips, shortcuts and new apps.",
      "Turns off \"Show recommendations for tips, shortcuts, new apps and more\" in Windows 11's Start menu.", "Fewer distractions",
      [("HKCU", ADV, "Start_IrisRecommendations", 0, 1)], available=WIN11, on="Off", off="On"),
    # ------------------------------------------------------------------ Privacy
    S("advertising_id", "Turn off the advertising ID", "Privacy",
      "Apps can't use an ID to show you personalised ads.",
      "Turns off \"Let apps show me personalized ads by using my advertising ID\".", "Privacy",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 0, 1)], on="Off", off="On"),
    S("tailored_experiences", "Turn off tailored experiences", "Privacy",
      "Microsoft stops using your diagnostic data for tips and ads.",
      "Turns off \"Tailored experiences\" in Privacy settings.", "Privacy",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Privacy", "TailoredExperiencesWithDiagnosticDataEnabled", 0, 1)],
      on="Off", off="On"),
    S("telemetry_basic", "Send only required diagnostic data", "Privacy",
      "Windows sends Microsoft only the required diagnostic data, not the optional extras.",
      "Sets diagnostic data to \"Required\" (the lowest level Windows Home and Pro allow), using Windows' own policy. "
      "Updates, Defender and everything else keep working.", "Less background activity",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 1, None)],
      on="Required only", off="Windows default"),
    S("activity_history", "Turn off activity history", "Privacy",
      "Windows stops recording which apps and files you use.",
      "Turns off \"Store my activity history on this device\" and uploading it.", "Privacy",
      [("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\System", "PublishUserActivities", 0, 1),
       ("HKLM", r"SOFTWARE\Policies\Microsoft\Windows\System", "UploadUserActivities", 0, 1)], on="Off", off="On"),
    S("feedback_prompts", "No feedback requests", "Privacy",
      "Windows stops asking you to rate it.",
      "Sets \"Feedback frequency\" to Never.", "Fewer pop-ups",
      [("HKCU", r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0, None)], on="Never", off="Windows decides"),
    S("inking_typing", "Turn off typing personalisation", "Privacy",
      "Windows stops collecting what you type and write to build a dictionary.",
      "Turns off \"Inking & typing personalization\".", "Privacy",
      [("HKCU", r"Software\Microsoft\InputPersonalization", "RestrictImplicitInkCollection", 1, 0),
       ("HKCU", r"Software\Microsoft\InputPersonalization", "RestrictImplicitTextCollection", 1, 0),
       ("HKCU", r"Software\Microsoft\InputPersonalization\TrainedDataStore", "HarvestContacts", 0, 1)], on="Off", off="On"),
    S("online_speech", "Turn off online speech recognition", "Privacy",
      "Your voice isn't sent to Microsoft for recognition.",
      "Turns off \"Online speech recognition\". Discord, game voice chat and Windows' offline voice typing are not affected.",
      "Privacy",
      [("HKCU", r"Software\Microsoft\Speech_OneCore\Settings\OnlineSpeechPrivacy", "HasAccepted", 0, None)], on="Off", off="On"),
    S("track_apps", "Don't track app launches", "Privacy",
      "Start and search stop ranking apps by how often you open them.",
      "Turns off \"Let Windows improve Start and search results by tracking app launches\".", "Privacy",
      [("HKCU", ADV, "Start_TrackProgs", 0, 1)], on="Off", off="On"),
    S("recent_files", "Don't show recent files in Start and jump lists", "Privacy",
      "Start and taskbar jump lists stop listing files you opened recently.",
      "Turns off \"Show recently opened items in Start, Jump Lists and File Explorer\".", "Privacy",
      [("HKCU", ADV, "Start_TrackDocs", 0, 1)], on="Off", off="On"),
    S("remote_assistance", "Turn off Remote Assistance", "Privacy",
      "Nobody can be invited to see and control this PC through Remote Assistance.",
      "Turns off \"Allow Remote Assistance connections to this computer\". Remote Desktop, Discord screen share and TeamViewer "
      "aren't affected. A common target of phone scams.", "Security",
      [("HKLM", r"SYSTEM\CurrentControlSet\Control\Remote Assistance", "fAllowToGetHelp", 0, 1)], on="Off", off="On"),
    # ------------------------------------------------------------------ Windows & Explorer
    S("file_extensions", "Show file extensions", "Windows",
      "See the real file type (game.exe vs game.exe.txt), also safer.",
      "Turns off \"Hide extensions for known file types\" in File Explorer. Helps spot fake files like \"skin.png.exe\".",
      "Convenience",
      [("HKCU", ADV, "HideFileExt", 0, 1)], on="Shown", off="Hidden"),
    S("explorer_this_pc", "Open File Explorer to This PC", "Windows",
      "File Explorer opens on your drives instead of Home/Quick access.",
      "Sets \"Open File Explorer to\" This PC.", "Convenience",
      [("HKCU", ADV, "LaunchTo", 1, 2)], on="This PC", off="Home"),
    S("end_task", "Add \"End task\" to the taskbar", "Windows",
      "Right-click a frozen game on the taskbar to close it instantly.",
      "Turns on Windows 11's \"End task\" option in the taskbar right-click menu (Settings → System → For developers).",
      "Convenience",
      [("HKCU", ADV + r"\TaskbarDeveloperSettings", "TaskbarEndTask", 1, 0)],
      available=_build_at_least(22631, "needs Windows 11 23H2 or newer"), on="On", off="Off"),
    S("shake_off", "Turn off title bar window shake", "Windows",
      "Shaking a window no longer minimises every other window.",
      "Turns off Aero Shake.", "Convenience",
      [("HKCU", ADV, "DisallowShaking", 1, 0)], on="Off", off="On"),
    S("autoplay_off", "Turn off AutoPlay", "Windows",
      "Nothing opens by itself when you plug in a USB stick or phone.",
      "Turns off AutoPlay for all media and devices. Also a little safer.", "Convenience",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers", "DisableAutoplay", 1, 0)],
      on="Off", off="On"),
    S("hover_time", "Faster hover pop-ups", "Windows",
      "Tooltips and taskbar previews appear sooner when you hover.",
      "Sets the mouse hover time from 400 ms to 100 ms.", "Snappier Windows",
      [("HKCU", r"Control Panel\Mouse", "MouseHoverTime", "100", "400")], note="Takes effect after you sign out",
      on="100 ms", off="400 ms"),
    # ------------------------------------------------------------------ Cleanup
    S("storage_sense", "Turn on Storage Sense", "Cleanup",
      "Windows empties temp files and the old Recycle Bin by itself when space runs low.",
      "Turns on Storage Sense, Windows' own automatic cleanup, with its default schedule.", "Disk space",
      [("HKCU", r"Software\Microsoft\Windows\CurrentVersion\StorageSense\Parameters\StoragePolicy", "01", 1, 0)],
      on="On", off="Off"),
    HibernateTweak(),
]
