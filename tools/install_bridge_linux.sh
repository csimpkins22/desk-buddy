#!/bin/bash
# Install (or update) the Desk Buddy bridge and app watcher on Linux as systemd user services.
#   deskbuddy-bridge.service     Python bridge: Claude Code hooks + Chat state -> Lump over USB or Wi-Fi
#   deskbuddy-appwatch.service   reads the Claude app's accessibility tree (AT-SPI) for Chat status and
#                                usage, since Chat has no hooks (tools/appwatch_linux.py)
# Runtime lives in ~/.desk-buddy, same as on macOS:
#   venv/  bridge.py  appwatch.py  bridge.log  bridge.out  appwatch.out  sounds/
# The app only shows its pages to the watcher when started with --force-renderer-accessibility, so
# this adds that flag to the app's launcher (~/.local/share/applications/com.anthropic.Claude.desktop).
# Which app is in front is read with xprop, so that part needs an X11 session (or XWayland apps).
# Uninstall: tools/install_bridge.sh --uninstall
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RT="$HOME/.desk-buddy"
UNIT="deskbuddy-bridge.service"
WUNIT="deskbuddy-appwatch.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
LAUNCHER="$APPS/com.anthropic.Claude.desktop"
PACKAGED="/usr/share/applications/com.anthropic.Claude.desktop"
FLAG="--force-renderer-accessibility"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now "$UNIT" "$WUNIT" 2>/dev/null || true
  rm -f "$UNIT_DIR/$UNIT" "$UNIT_DIR/$WUNIT"
  systemctl --user daemon-reload
  # our launcher: remove it, and the app writes its own again at its next start
  if [ -f "$LAUNCHER" ] && grep -q -- "$FLAG" "$LAUNCHER"; then rm -f "$LAUNCHER"; fi
  echo "Bridge and app watcher removed (runtime left in $RT; restart Claude to drop $FLAG)."
  exit 0
fi

mkdir -p "$RT" "$UNIT_DIR"
if [ ! -x "$RT/venv/bin/python" ]; then
  python3 -m venv "$RT/venv" || { echo "python3 -m venv failed: install python3-venv (Debian/Ubuntu) and retry"; exit 1; }
fi
"$RT/venv/bin/pip" -q install --disable-pip-version-check --upgrade pip
"$RT/venv/bin/pip" -q install --disable-pip-version-check pyserial icalendar recurring-ical-events jeepney
cp "$ROOT/tools/buddy_bridge.py" "$RT/bridge.py"
cp "$ROOT/tools/appwatch_linux.py" "$RT/appwatch.py"
# Lump's voice: renders the WAVs, and installs sounds.json (which moments make a noise) the first time.
python3 "$ROOT/tools/make_sounds.py"
# ...and the sound effects for his tap gags (tap_<gag>.wav), timed to the drawings in design/lump.html.
python3 "$ROOT/tools/make_gag_sounds.py"

unit() {   # unit <file> <description> <script> <log>
  cat > "$UNIT_DIR/$1" <<EOF
[Unit]
Description=$2
After=graphical-session.target

[Service]
ExecStart=$RT/venv/bin/python -u $RT/$3
Restart=always
RestartSec=3
StandardOutput=append:$RT/$4
StandardError=append:$RT/$4

[Install]
WantedBy=default.target
EOF
}
unit "$UNIT" "Desk Buddy bridge (Claude Code -> Lump)" bridge.py bridge.out
unit "$WUNIT" "Desk Buddy app watcher (Claude app Chat status -> bridge)" appwatch.py appwatch.out

# The launcher. The app writes ~/.local/share/applications/com.anthropic.Claude.desktop itself at
# every start (from the packaged one, marked X-Claude-Generated=true), but leaves a file without that
# mark alone. So: take its version, add the flag to every Exec= line and drop the mark. (The menu
# actions then stay as they are now; rerun this after an app update to pick up new ones.)
LAUNCHER_CHANGED=0
if ! grep -q -- "$FLAG" "$LAUNCHER" 2>/dev/null; then
  SRC="$LAUNCHER"; [ -f "$SRC" ] || SRC="$PACKAGED"
  if [ -f "$SRC" ]; then
    mkdir -p "$APPS"
    [ -f "$LAUNCHER" ] && cp "$LAUNCHER" "$RT/com.anthropic.Claude.desktop.bak"
    { echo "# Desk Buddy: Exec lines start Claude with $FLAG so tools/appwatch_linux.py can read"
      echo "# Chat status. Without X-Claude-Generated=true the app no longer rewrites this file."
      sed -E -e '/^X-Claude-Generated=/d' -e "s#^(Exec=[^ ]*claude-desktop)( |\$)#\\1 $FLAG\\2#" "$SRC"
    } > "$LAUNCHER.new"
    mv "$LAUNCHER.new" "$LAUNCHER"
    command -v update-desktop-database >/dev/null && update-desktop-database "$APPS" 2>/dev/null || true
    LAUNCHER_CHANGED=1
  fi
fi

# xprop (which app is in front) needs the X display. Most desktops hand it to systemd at login;
# pass on this session's in case this one didn't.
[ -n "${DISPLAY:-}" ] && systemctl --user import-environment DISPLAY XAUTHORITY 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable "$UNIT" "$WUNIT" 2>/dev/null
systemctl --user restart "$UNIT" "$WUNIT"

sleep 3
curl -s -m 2 http://127.0.0.1:47823/status && echo
echo "Bridge and app watcher running (systemctl --user status $UNIT $WUNIT; logs in $RT)."
if [ ! -f "$LAUNCHER" ]; then
  echo "Note: no Claude launcher found: start Claude with $FLAG for Chat status and usage."
else
  PID="$(pgrep -o -x claude-desktop 2>/dev/null || true)"
  if [ -n "$PID" ] && ! tr '\0' ' ' < "/proc/$PID/cmdline" | grep -q -- "$FLAG"; then
    echo "Quit Claude and start it again from its launcher, so it runs with $FLAG: that's what"
    echo "lets the app watcher see Chat status and usage."
  elif [ "$LAUNCHER_CHANGED" = 1 ]; then
    echo "Claude's launcher now starts it with $FLAG (previous version in $RT)."
  fi
fi
if ! id -nG | tr ' ' '\n' | grep -qxE 'dialout|uucp'; then
  echo "Note: to reach Lump over USB your user must be able to open /dev/ttyACM*/ttyUSB*:"
  echo "  sudo usermod -aG dialout \"$USER\"   (uucp on Arch), then log out and back in."
fi
command -v xprop >/dev/null || echo "Note: install xprop (x11-utils) so he knows when you're looking at Claude."
command -v pw-play >/dev/null || command -v paplay >/dev/null || command -v aplay >/dev/null \
  || echo "Note: no sound player found (pw-play, paplay or aplay), so he'll stay quiet."
