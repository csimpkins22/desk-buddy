#!/bin/bash
# Install (or update) the Desk Buddy bridge on Linux as a systemd user service.
#   deskbuddy-bridge.service   Python bridge: Claude Code hooks -> Lump over USB or Wi-Fi
# Runtime lives in ~/.desk-buddy, same as on macOS:
#   venv/  bridge.py  bridge.log  bridge.out  sounds/
# There is no app watcher on Linux yet, so Chat and Cowork don't change his mood; Claude Code does.
# Which app is in front is read with xprop, so that part needs an X11 session (or XWayland apps).
# Uninstall: tools/install_bridge.sh --uninstall
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RT="$HOME/.desk-buddy"
UNIT="deskbuddy-bridge.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now "$UNIT" 2>/dev/null || true
  rm -f "$UNIT_DIR/$UNIT"
  systemctl --user daemon-reload
  echo "Bridge removed (runtime left in $RT)."
  exit 0
fi

mkdir -p "$RT" "$UNIT_DIR"
if [ ! -x "$RT/venv/bin/python" ]; then
  python3 -m venv "$RT/venv" || { echo "python3 -m venv failed: install python3-venv (Debian/Ubuntu) and retry"; exit 1; }
fi
"$RT/venv/bin/pip" -q install --disable-pip-version-check --upgrade pip
"$RT/venv/bin/pip" -q install --disable-pip-version-check pyserial icalendar recurring-ical-events
cp "$ROOT/tools/buddy_bridge.py" "$RT/bridge.py"
# Lump's voice: renders the WAVs, and installs sounds.json (which moments make a noise) the first time.
python3 "$ROOT/tools/make_sounds.py"
# ...and the sound effects for his tap gags (tap_<gag>.wav), timed to the drawings in design/lump.html.
python3 "$ROOT/tools/make_gag_sounds.py"

cat > "$UNIT_DIR/$UNIT" <<EOF
[Unit]
Description=Desk Buddy bridge (Claude Code -> Lump)
After=graphical-session.target

[Service]
ExecStart=$RT/venv/bin/python -u $RT/bridge.py
Restart=always
RestartSec=3
StandardOutput=append:$RT/bridge.out
StandardError=append:$RT/bridge.out

[Install]
WantedBy=default.target
EOF
# xprop (which app is in front) needs the X display. Most desktops hand it to systemd at login;
# pass on this session's in case this one didn't.
[ -n "${DISPLAY:-}" ] && systemctl --user import-environment DISPLAY XAUTHORITY 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable "$UNIT" >/dev/null
systemctl --user restart "$UNIT"

sleep 3
curl -s -m 2 http://127.0.0.1:47823/status && echo
echo "Bridge running (systemctl --user status $UNIT; log in $RT/bridge.log)."
if ! id -nG | tr ' ' '\n' | grep -qxE 'dialout|uucp'; then
  echo "Note: to reach Lump over USB your user must be able to open /dev/ttyACM*/ttyUSB*:"
  echo "  sudo usermod -aG dialout \"$USER\"   (uucp on Arch), then log out and back in."
fi
command -v xprop >/dev/null || echo "Note: install xprop (x11-utils) so he knows when you're looking at Claude."
command -v pw-play >/dev/null || command -v paplay >/dev/null || command -v aplay >/dev/null \
  || echo "Note: no sound player found (pw-play, paplay or aplay), so he'll stay quiet."
