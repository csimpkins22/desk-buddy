# Lump, a desk buddy for Claude

<img src="design/media/lump-header.jpg" alt="Lump wearing sunglasses under a disco ball inside a small glass display" width="100%">

Lump is a little orange blob that sits on my desk and tells me what Claude is doing. He works while Claude works, waves when it needs me, and celebrates when it finishes.

I started with [Joe Bentham’s Lump](https://github.com/joebentham/desk-buddy). In this fork, I added a custom flipbook-style vector renderer that redraws each frame on the board from drawing instructions, a way to send him new animations over Wi-Fi, and a Claude Code skill that can make one and play it on the device. There are over 300 animations now, so depending on when you look over, he might be reacting to a failed test, having coffee, or riding a bike across the moon.

**[See Lump in action in the animation gallery.](https://csimpkins22.github.io/desk-buddy/)**

## What he does

- Shows whether Claude is working, waiting for you, or done. The counters in the corners tell you how many sessions are in each state.
- Goes from tangerine to red as you get close to your Claude usage limits.
- Reacts when you tap the glass. Sometimes it’s a banana peel. Sometimes it’s a cartoon bomb.
- Can also warn you about an upcoming meeting, hold up a letter for a Slack VIP, make little ocarina sounds, and go to sleep at night.

<img src="design/media/scenes-morning.jpg" alt="Lump waking up, drinking coffee, staring, and winking" width="100%">
<img src="design/media/scenes-daydream.jpg" alt="Lump bouncing to the moon, riding a rainbow, parachuting, and cycling" width="100%">
<img src="design/media/scenes-evening.jpg" alt="Lump sitting in flames, flipping a table, surviving a cartoon bomb, and stargazing" width="100%">

## Build one

You’ll need:

- A **Waveshare / SpotPear ESP32-S3-LCD-1.3** prism display. The one used here is the **ESP32-S3-LCD-1.3-C** option from [this listing](https://www.aliexpress.com/item/1005009887388696.html). Keep the stock case if you want to use the [3D-printable monitor mount](enclosure/print/).
- A **USB-C data cable** for the first flash.
- A **Mac** or a **Linux** machine to run the bridge, and **Claude Code**. The Claude desktop app is optional and adds Chat (and on a Mac, Cowork) status and your usage limits (see [Running the bridge on Linux](#running-the-bridge-on-linux) for what's different there).
- **Python 3**, [PlatformIO](https://platformio.org/) (`brew install platformio`), and the Xcode command line tools (`xcode-select --install`).

```bash
git clone https://github.com/csimpkins22/desk-buddy.git
cd desk-buddy
```

1. **Flash the display.** Plug it in and run `tools/flash.sh`. The script paces the upload because this board’s USB-serial chip can drop bytes during a standard PlatformIO upload on macOS. It works the same on Linux, where the board shows up as `/dev/ttyACM*` (your user needs to be in the `dialout` group).
2. **Install the bridge.** Run `tools/install_bridge.sh`. On Linux it runs `tools/install_bridge_linux.sh` instead (see below). It installs the bridge and a helper under `~/.desk-buddy`. If you use the Claude desktop app, allow `deskbuddy-appwatch` under **System Settings → Privacy & Security → Accessibility** so it can read Chat and Cowork status.
3. **Connect Claude Code.** Run `python3 tools/install_hooks.py`. This backs up `~/.claude/settings.json`, keeps your existing hooks, and adds the session hooks and usage status line. Start a Claude Code session and Lump should wake up.
4. **Set up Wi-Fi if you want clips or wireless updates.** Leave the USB cable connected and run `~/.desk-buddy/venv/bin/python tools/wifi_setup.py`. Use a 2.4 GHz network. The script sends the password directly to the board over USB. Once Lump shows up as `lump.local`, you can power him from a USB charger or a monitor port and update him with `python3 tools/ota.py`.

### Running the bridge on Linux

`tools/install_bridge.sh` sees Linux and installs the bridge and the app watcher as systemd user services (`deskbuddy-bridge.service`, `deskbuddy-appwatch.service`). It uses the same `~/.desk-buddy` folder and the same hooks as on a Mac. Remove it with `tools/install_bridge.sh --uninstall`. What's different:

- **USB:** the board shows up as `/dev/ttyACM*` or `/dev/ttyUSB*`. Your user needs to be in the `dialout` group (`uucp` on Arch).
- **Sound:** played with `pw-play` (PipeWire), falling back to `paplay` and then `aplay`.
- **Which app is in front:** read with `xprop`, so this needs an X11 session (or apps running under XWayland). Without it the bridge can't tell you've looked at a finished session, so his "check me" sparkle lasts until you reply there, or for 15 minutes.
- **Chat status and usage:** [`tools/appwatch_linux.py`](tools/appwatch_linux.py) reads two things:
  - **The app's accessibility tree, over AT-SPI.** This gives him almost everything. A responding chat (its **Stop response** button, "Claude is responding") makes him work, and he celebrates when it finishes. A chat still running in the sidebar keeps him busy while you look at another one. **Allow**/**Deny** buttons mean he needs you. The **Usage** label sets his colour. There's no permission to grant, but the app only shows its pages to the watcher when started with `--force-renderer-accessibility`.
  - **The app's desktop notifications, on the D-Bus session bus.** When the Claude window is hidden (on another i3 workspace, say), Chromium stops updating its tree, so a chat that stops to ask you something still looks busy. The app does send a "Claude needs your input to continue" notification, though. When the watcher sees one, he shows he needs you until you next bring that Claude window to the front. Then the tree takes over again.
- **Starting Claude with the flag:** the installer adds it to the app's launcher, `~/.local/share/applications/com.anthropic.Claude.desktop`. It also removes the launcher's `X-Claude-Generated=true` line, so the app stops rewriting the file. After installing, quit Claude and start it again from its launcher. After an app update, run the installer again to pick up any new launcher actions. If you start Claude some other way, for example from dmenu, put a small wrapper on your `PATH` ahead of `/usr/bin`, such as `~/bin/claude-desktop`:
  ```sh
  #!/bin/sh
  exec /usr/lib/claude-desktop/claude-desktop --force-renderer-accessibility "$@"
  ```
  The installer warns you if the running Claude doesn't have the flag. The Linux app has no Cowork.
- **Code sessions** in the Linux desktop app work as on a Mac: the bridge reads `~/.config/Claude` to see which session is on screen.
- The menu bar Lump (`tools/lumpbar`) is macOS-only.

### Calendar, Slack, and sound

The bridge picks up changes to `~/.desk-buddy/config.json` as you make them.

| Setting | What it does |
|---|---|
| `calendar_ics` | Takes a private iCal URL. Lump turns blue over the 10 minutes before a meeting and plays an alert. |
| `my_email` | Lets the calendar integration skip meetings you’ve declined. |
| `slack_token` | Takes a Slack user token (`xoxp-…`) from your private Slack app. DMs and mentions can trigger a paper plane. The read-only scopes are `im:read`, `im:history`, `mpim:read`, `mpim:history`, `users:read`, and `search:read`. |
| `slack_vips` | Takes names as they appear in Slack. Lump holds up a letter while a DM from one of them is unread. |
| `auto_clips` | Set to `false` to turn off automatic clip playback. |

Sound settings live in `~/.desk-buddy/sounds.json`. Set `"enabled": false` to mute him. For a second Claude Code profile, run `python3 tools/install_hooks.py --config-dir ~/.claude-work`.

### Lump on your Mac

There’s also a tiny version that sits by your MacBook’s notch, or in the menu bar on a Mac without one. It mirrors the desk display and hides when your desk monitor is connected and the physical Lump is online. Right-click to choose a desk monitor or select **All the Time**. You can also open **Lump** from Spotlight to get to that menu.

```bash
python3 tools/lumpbar/bake.py  # Requires Google Chrome
zsh tools/lumpbar/build.sh     # Builds and opens ~/Applications/Lump.app
```

To start it at login, add `Lump.app` under **System Settings → General → Login Items**.

## Make him do something new

Open Claude Code in this repo and ask it to make Lump do something. “Make him juggle” is enough to get started. The `lump-clip` skill writes the clip, bakes it, and plays it on the display. Fast mode can get an idea onto the screen in about a minute. There’s also a mode that reviews every frame.

If you want to write one yourself, start with [`coffee.js`](design/clips/coffee.js) and the [clip guide](design/clips/README.md). [`design/clip_kit.js`](design/clip_kit.js) has props, faces, and camera moves you can reuse.

```bash
python3 tools/export_frames.py --clip coffee --sheet coffee.png
python3 tools/export_frames.py --clip coffee --gif coffee.gif
python3 tools/export_frames.py --clip all
curl -X POST --data coffee 127.0.0.1:47823/play
```

GIF export needs ffmpeg. Clips need Wi-Fi and an awake Mac. The display can keep up to 32 clips in memory until it restarts. The bridge can also play clips automatically when Claude finishes, runs tests, needs an answer, or sits idle.

## How the drawing works

Claude drew Lump in code. His face, transitions, and tap reactions all live in [`design/lump.html`](design/lump.html). When you bake the art, the exporter records the Canvas drawing calls and checks that the ESP32 renderer can reproduce each frame. Most frames fit in about a kilobyte, roughly an eighth of what they took as pixels. Frames the renderer can’t reproduce are stored as pixels. The board plays them at 24 fps.

To work on his core animations, start the preview and open <http://localhost:8767/lump.html#gags>. The page reloads when you save, and you can pause and step through the frames.

```bash
python3 tools/export_frames.py 8767
```

When you’re happy with the result, bake it with `python3 tools/export_frames.py --bake`. You’ll need Google Chrome and the Xcode command line tools. That writes `firmware/data/lump.bin`. Send it over Wi-Fi with `python3 tools/ota.py --art`, or use `tools/flash.sh` over USB.

## Where things live

| Path | What’s there |
|---|---|
| [`tools/buddy_bridge.py`](tools/buddy_bridge.py) | The bridge (macOS and Linux). It combines Claude’s session events and optional inputs into a state for the display. |
| [`tools/appwatch/`](tools/appwatch/) | The Swift helper that reads Chat and Cowork status on a Mac. |
| [`tools/appwatch_linux.py`](tools/appwatch_linux.py) | Its Linux counterpart: the app's accessibility tree over AT-SPI, plus its desktop notifications. |
| [`firmware/src/main.cpp`](firmware/src/main.cpp) and [`firmware/src/vec.h`](firmware/src/vec.h) | The frame player, drawing code, and device protocol. |
| [`tools/export_frames.py`](tools/export_frames.py) | The frame exporter and renderer checks. |
| [`design/device/`](design/device/) | The Blender model and video scripts. The model uses the real dimensions of the prism and plays Lump’s actual animations on its screen. |
| [`enclosure/`](enclosure/) | The adjustable monitor mount and [ready-to-print files](enclosure/print/). |

The bridge exposes `http://127.0.0.1:47823/status` for debugging and `http://127.0.0.1:47823/play` for listing animations. You can run the bridge tests without the display.

```bash
~/.desk-buddy/venv/bin/python -m unittest discover -s tests
```

## Credit and license

Lump was created by [Joe Bentham](https://github.com/joebentham/desk-buddy). The code and 3D models are [MIT](LICENSE). The character, drawings, animations, and sounds are [CC BY-NC 4.0](LICENSE-ART.md). Credit Joe if you share your build or remix.
