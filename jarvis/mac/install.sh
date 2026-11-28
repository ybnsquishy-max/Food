#!/bin/bash
# Installs the Jarvis Mac helper for the current user (no admin password needed).
#   Install:    curl -fsSL <site>/jarvis/mac/install.sh | bash -s <pairing-code> <site>/jarvis/mac
#   Uninstall:  bash "$HOME/Library/Application Support/JarvisMac/uninstall.sh"
set -e
CODE="${1:-}"; BASE="${2:-https://ybnsquishy-max.github.io/Food/jarvis/mac}"
DIR="$HOME/Library/Application Support/JarvisMac"
LABEL="com.jarvis.machelper"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if ! [[ $CODE =~ ^J1\.[a-f0-9]{24}\.[a-f0-9]{64}$ ]]; then
  echo "That pairing code doesn't look right. Copy the whole command again from Jarvis → Settings → Your Mac."; exit 1
fi

mkdir -p "$DIR" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
printf '%s\n' "$CODE" > "$DIR/pairing"; chmod 600 "$DIR/pairing"
curl -fsSL "$BASE/jarvis-mac.sh" -o "$DIR/jarvis-mac.sh"
chmod 700 "$DIR/jarvis-mac.sh"

cat > "$DIR/uninstall.sh" <<UNINSTALL
#!/bin/bash
launchctl bootout "gui/\$(id -u)/$LABEL" 2>/dev/null || launchctl unload "$PLIST" 2>/dev/null
rm -f "$PLIST"; rm -rf "$DIR"
echo "Jarvis Mac helper removed."
UNINSTALL
chmod 700 "$DIR/uninstall.sh"

cat > "$PLIST" <<PLISTXML
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/jarvis-mac.sh</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$HOME/Library/Logs/JarvisMac.log</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/JarvisMac.log</string>
</dict></plist>
PLISTXML

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || launchctl load -w "$PLIST"

cat <<DONE

✅ Jarvis is connected to this Mac. It starts automatically when you log in.
   Go back to Jarvis on your phone and tap "Test connection".

To keep the Mac reachable (System Settings → Energy, or Energy Saver):
   • turn ON  "Prevent automatic sleeping when the display is off"
   • turn ON  "Start up automatically after a power failure"
The first time you use music, restart or shut down, the Mac may ask to allow
"bash" to control Music/Spotify/System Events — click Allow.

To remove it later:  bash "$DIR/uninstall.sh"
DONE
