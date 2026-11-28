# Mise

Kitchen notes, step-by-step methods and a pantry count in one installable app.
It combines the earlier **Bench Notes** and **Pantry** pages.

- **Notes**: snap class notes or pick photos, label them, print them, or convert them to a method with your own Anthropic API key.
- **Method**: numbered docket tickets with temp/time and allergen fields (FSANZ allergen quick-picks), reorder, print.
- **Pantry**: sections colour-coded by chopping-board colour, +/− stock counts, anything at zero is flagged **86**.

Everything is stored on the device (localStorage). Nothing is sent anywhere except photos you choose to convert.

## Install it like a normal app

The app is a Progressive Web App in [`app/`](app). Once it's hosted:

- **Android / Chrome / Edge (desktop too):** open the site and tap **Install** in the top bar (or browser menu → *Install app*).
- **iPhone / iPad:** open it in Safari → **Share** → **Add to Home Screen**.

It gets its own icon, opens full screen, and works offline.

## Hosting (one-time setup)

1. Merge to `main`.
2. In the GitHub repo go to **Settings → Pages** and set **Source** to **GitHub Actions**.
3. The `Deploy Mise app` workflow publishes `app/` to `https://<your-username>.github.io/<repo>/`.

## Automatic updates

Every push to `main` that touches `app/` redeploys. The workflow stamps a new build id into `sw.js`, so each installed copy notices the change the next time it's opened (and every 30 minutes while open), downloads it in the background, and reloads itself. If you're in the middle of typing, it waits until you leave the app or tap **Update now**. The current version is shown in **Settings → Updates**.

## Run locally

```sh
npx http-server app -p 8080
```

Then open http://localhost:8080.

## Jarvis

A voice assistant in [`jarvis/`](jarvis), published at `https://<your-username>.github.io/<repo>/jarvis/`. Install it the same way as the other apps.

- **Talk**: tap the glowing core (or press Space) and speak. Replies are spoken aloud and shown on screen. Tap again to interrupt.
- **Hands-free**: the waveform button turns on wake-word mode. Say “Jarvis, …” while the app is open on screen.
- **Does things**: timers (“set a pasta timer for 8 minutes”), remembers facts you ask it to keep, opens links, and can search the web for current info.
- **Brain**: Google Gemini on its free tier by default. Get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey) (no card) and paste it into Settings. You can switch to Claude in Settings if you have Anthropic API credit.

Voice input works in Chrome, Edge and Safari; Firefox can type only. The key, memories and conversation stay on the device. Messages go only to the brain you picked (Google or Anthropic).

### Jarvis on your Mac

Jarvis can control a Mac from anywhere: open or quit apps and websites, play/pause and skip music, set the volume, lock, sleep, restart or shut down, report whether the Mac is on, and show or speak messages on it.

1. In Jarvis go to **Settings → Your Mac → Connect my Mac**.
2. Copy the command it shows, paste it into **Terminal** on the Mac, press Return.
3. Tap **Test connection**.

How it works: the phone and Mac swap short messages through the free [ntfy.sh](https://ntfy.sh) relay. Each command is signed with a private pairing code and expires after two minutes, and the Mac helper ([`jarvis/mac/jarvis-mac.sh`](jarvis/mac/jarvis-mac.sh)) only runs a fixed list of actions. Messages aren't encrypted, so the relay could see commands like "open Spotify" or the text of a notification, but nobody without the pairing code can make the Mac do anything.

A Mac that is fully shut down can't be turned on remotely. In System Settings → Energy, turn on "Prevent automatic sleeping when the display is off" and "Start up automatically after a power failure". Remove the helper with `bash "$HOME/Library/Application Support/JarvisMac/uninstall.sh"`.

### Live voice

With Gemini as the brain, **Voice mode → Live** (the default) turns a tap on the core into a live call: your voice streams to Gemini's Live API over a WebSocket and it answers in its own voice (Charon by default), usually in well under a second. Transcripts of both sides appear in the chat, tools (timers, memory, links, Mac control, Google Search) work during the call, and typed messages go into the call too. Tap the core to hang up; calls end by themselves after a quiet minute unless hands-free is on. If live voice isn't available for the key, Jarvis falls back to the classic voice (speech recognition + the phone's voice).
