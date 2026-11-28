#!/bin/bash
# Jarvis Mac helper
# Listens for commands from the Jarvis app on your phone and runs ONLY the actions listed in run_action below.
# Every command must be signed with your private pairing code, be less than 2 minutes old, and never repeat,
# so nobody else can make your Mac do anything. Remove it any time with:  bash "$HOME/Library/Application Support/JarvisMac/uninstall.sh"
set -u

DIR="${JARVIS_DIR:-$HOME/Library/Application Support/JarvisMac}"
RELAY="${JARVIS_RELAY:-https://ntfy.sh}"
CODE="$(tr -d ' \n\r' < "$DIR/pairing")"
IFS=. read -r VER TOPIC SECRET <<< "$CODE"
if [ "$VER" != "J1" ] || [ -z "$TOPIC" ] || [ -z "$SECRET" ]; then echo "Bad pairing code in $DIR/pairing"; exit 1; fi
IN="jv-$TOPIC-c"; OUT="jv-$TOPIC-r"
SEEN="$DIR/seen"; touch "$SEEN"

log()  { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }
hmac() { printf '%s' "$1" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.*= *//'; }
b64e() { printf '%s' "$1" | base64 | tr -d '\n'; }
b64d() { printf '%s' "$1" | base64 -d 2>/dev/null || printf '%s' "$1" | base64 -D 2>/dev/null; }

reply() { # nonce ok|error text
  local body; body="$(date +%s)|$1|$2|$(b64e "$3")"
  curl -s -m 15 -d "$body|$(hmac "$body")" "$RELAY/$OUT" > /dev/null
}

NAME_RE="^[A-Za-z0-9 ._&+'()-]{1,60}$"
URL_RE='^https?://[^[:space:]"]+$'
NUM_RE='^[0-9]{1,3}$'

osa_argv() { # applescript-body arg  — the argument is passed separately, never spliced into the script
  /usr/bin/osascript -e 'on run argv' -e "$1" -e 'end run' "$2" 2>&1
}
music_app() { if pgrep -xq Spotify; then echo Spotify; else echo Music; fi; }
front_app() { lsappinfo info -only name "$(lsappinfo front)" 2>/dev/null | sed -n 's/.*"LSDisplayName"="\(.*\)".*/\1/p'; }

# Sets RESULT and STATUS. AFTER holds a command to run after replying (for sleep/restart/shut down).
run_action() {
  local action="$1" v="$2"
  STATUS=ok; RESULT=""; AFTER=""
  case "$action" in
    status)
      local vol up front
      vol="$(/usr/bin/osascript -e 'output volume of (get volume settings)' 2>/dev/null)"
      up="$(uptime | sed 's/.*up \([^,]*\),.*/\1/')"
      front="$(front_app)"
      RESULT="Your Mac ($(scutil --get ComputerName 2>/dev/null || hostname)) is on. macOS $(sw_vers -productVersion 2>/dev/null), up $up, volume ${vol:-unknown}%${front:+, using $front}." ;;
    open_app)
      [[ $v =~ $NAME_RE ]] || { STATUS=error; RESULT="That isn't a valid app name."; return; }
      if open -a "$v" 2>/dev/null; then RESULT="Opened $v."; else STATUS=error; RESULT="Couldn't find an app called $v on the Mac."; fi ;;
    quit_app)
      [[ $v =~ $NAME_RE ]] || { STATUS=error; RESULT="That isn't a valid app name."; return; }
      if ! pgrep -xiq "$v"; then RESULT="$v wasn't running."; return; fi
      osa_argv 'tell application (item 1 of argv) to quit' "$v" > /dev/null; RESULT="Quit $v." ;;
    open_url)
      [[ $v =~ $URL_RE ]] || { STATUS=error; RESULT="Only http or https links can be opened."; return; }
      open "$v"; RESULT="Opened the link on the Mac." ;;
    play_pause|next_track|previous_track)
      local app cmd; app="$(music_app)"
      case "$action" in play_pause) cmd=playpause;; next_track) cmd="next track";; *) cmd="previous track";; esac
      local out; out="$(/usr/bin/osascript -e "tell application \"$app\" to $cmd" 2>&1)" \
        && RESULT="Done ($app)." || { STATUS=error; RESULT="$app didn't respond: $out"; } ;;
    set_volume)
      [[ $v =~ $NUM_RE ]] && [ "$v" -le 100 ] || { STATUS=error; RESULT="Volume must be 0 to 100."; return; }
      /usr/bin/osascript -e "set volume output volume $v" -e "set volume without output muted" > /dev/null; RESULT="Volume set to $v%." ;;
    mute)   /usr/bin/osascript -e "set volume with output muted" > /dev/null; RESULT="Muted." ;;
    unmute) /usr/bin/osascript -e "set volume without output muted" > /dev/null; RESULT="Unmuted." ;;
    lock)   pmset displaysleepnow; RESULT="The Mac's screen is off and locked (if it asks for your password after sleep)." ;;
    sleep)  RESULT="Putting the Mac to sleep. It won't hear me again until it wakes."; AFTER="pmset sleepnow" ;;
    restart)  RESULT="Restarting the Mac."; AFTER="/usr/bin/osascript -e 'tell application \"System Events\" to restart'" ;;
    shutdown) RESULT="Shutting the Mac down. I can't turn it back on remotely."; AFTER="/usr/bin/osascript -e 'tell application \"System Events\" to shut down'" ;;
    notify)
      [ -n "$v" ] && [ ${#v} -le 300 ] || { STATUS=error; RESULT="The message must be 1 to 300 characters."; return; }
      osa_argv 'display notification (item 1 of argv) with title "Jarvis" sound name "Glass"' "$v" > /dev/null; RESULT="Shown on the Mac." ;;
    say)
      [ -n "$v" ] && [ ${#v} -le 300 ] || { STATUS=error; RESULT="The message must be 1 to 300 characters."; return; }
      say -- "$v" & RESULT="Said it out loud on the Mac." ;;
    *) STATUS=error; RESULT="Unknown action." ;;
  esac
}

handle() {
  local line="$1" ts nonce action vb sig now
  [ -z "$line" ] && return
  IFS='|' read -r ts nonce action vb sig <<< "$line"
  [ -n "${sig:-}" ] || return
  [ "$(hmac "$ts|$nonce|$action|$vb")" = "$sig" ] || { log "ignored a message with a bad signature"; return; }
  now=$(date +%s)
  [ $((now - ts)) -le 120 ] && [ $((ts - now)) -le 120 ] || { log "ignored an old message"; return; }
  grep -qx "$nonce" "$SEEN" && { log "ignored a repeated message"; return; }
  echo "$nonce" >> "$SEEN"; tail -n 300 "$SEEN" > "$SEEN.tmp" && mv "$SEEN.tmp" "$SEEN"
  local v; v="$(b64d "$vb")"
  run_action "$action" "$v"
  log "$action -> $STATUS: $RESULT"
  reply "$nonce" "$STATUS" "$RESULT"
  [ -n "$AFTER" ] && { sleep 2; eval "$AFTER"; }
}

log "Jarvis Mac helper started (relay $RELAY)"
while true; do
  # one long-lived connection to the relay; reconnects automatically
  curl -sN -m 3600 "$RELAY/$IN/raw" | while IFS= read -r line; do handle "$line"; done
  sleep 3
done
