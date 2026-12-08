# gestify

> Control your Linux desktop with hand gestures. No mouse, no keyboard.

gestify uses a webcam and geometric rules. It requires no recordings, gesture training, or account.

## Requirements

- Linux on **X11**, with an EWMH window manager and a webcam (Kali/Xfce is the target).
- **Python 3.11** with `venv` support. If your distro does not provide it, install it separately and set `GESTIFY_PYTHON=/path/to/python3.11` before installing.
- `xdotool`, `wmctrl`, and Qt runtime libraries. The installer installs the system packages on apt-based distributions and creates an isolated Python environment.

## Install

```bash
git clone https://github.com/OTHvH/gestify
cd gestify
bash install.sh
```

The installer works from any directory when given its path. It installs the app under `~/.local/share/gestify`, creates `~/.local/bin/gestify`, enables autostart for your user, and launches the first-run guide. Use `--no-autostart`, `--no-launch`, or `--skip-system` to opt out of those installer steps. If installing system packages yourself, see the `apt-get` line in `install.sh`.

The first launch needs access to `storage.googleapis.com` to download the public MediaPipe landmark detector. The detector is cached in `~/.config/gestify`; camera frames are processed locally and never saved.

## Default gestures

| Gesture | Action |
|---|---|
| Right hand, 1 finger straight up | Workspace 1 |
| Right hand, index and middle up | Workspace 2 |
| Right hand, index through ring up | Workspace 3 |
| Right hand, four fingers up with thumb tucked | Workspace 4 |
| Right open palm, swipe right | Next workspace |
| Left open palm, swipe left | Previous workspace |
| Two fists | Minimize windows on the current workspace |
| Right index diagonally up-left | Snap focused window to the top-left quarter |
| Right index diagonally down-left | Snap focused window to the bottom-left quarter |
| Right fist, then open and spread all fingers | Grow focused window |
| Right open palm, then close into a fist | Shrink focused window |
| Right thumb and index pinch, then move | Drag focused window; release the pinch to drop |

Directions use the mirrored view shown by the overlay. Hold the final pose briefly and release it before repeating. The guide shows [pose diagrams](assets/gestures/) on first run. If a numbered workspace does not exist, configure more workspaces in your desktop settings. Pinch drag targets the current focused window.

## Launch, quit, and autostart

```bash
~/.local/bin/gestify --device 0
~/.local/bin/gestify --no-welcome
```

Press **Ctrl+C** in the launching terminal. To stop an autostarted instance, send it `SIGTERM` via your process manager. To disable autostart, remove `~/.config/autostart/gestify.desktop`. Run `bash uninstall.sh` to remove the app, launcher, and its autostart entry; your preferences and detector cache are retained.

## Developer mode

Run `~/.local/bin/gestify --dev` for a draggable diagnostics HUD with the latest prediction, confidence, confirmation progress, FPS, and five recent actions. The red quit button stops the app. There is no training or recording interface.

To run from source: create `.venv` with Python 3.11, install `requirements.txt`, and run `.venv/bin/python src/main.py --dev`. Run `PYTHONPATH=src python3.11 -m unittest discover -s tests` or `rake test` for recognition tests.
