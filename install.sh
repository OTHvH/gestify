#!/usr/bin/env bash
set -euo pipefail

source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
install_dir="$HOME/.local/share/gestify"
launcher="$HOME/.local/bin/gestify"
autostart="$HOME/.config/autostart/gestify.desktop"
python="${GESTIFY_PYTHON:-python3.11}"
system=1
start=1
login=1

for option in "$@"; do
    case "$option" in
        --skip-system) system=0 ;;
        --no-launch) start=0 ;;
        --no-autostart) login=0 ;;
        --help)
            echo 'Usage: install.sh [--skip-system] [--no-autostart] [--no-launch]'
            exit 0 ;;
        *) echo "Unknown installer option: $option" >&2; exit 2 ;;
    esac
done

echo '→ Installing gestify'
if ! grep -qiE 'debian|ubuntu|kali' /etc/os-release; then
    echo 'Warning: gestify targets Debian, Ubuntu and Kali.'
fi

if [[ -e "$install_dir" && ! -f "$install_dir/.gestify-install" ]] || [[ -L "$install_dir" ]]; then
    echo "Refusing to overwrite an existing directory: $install_dir" >&2
    exit 1
fi
if [[ -e "$launcher" || -L "$launcher" ]] && ! grep -qx '# Managed by gestify' "$launcher"; then
    echo "Refusing to overwrite an existing launcher: $launcher" >&2
    exit 1
fi
if (( login )) && [[ -e "$autostart" || -L "$autostart" ]] && ! grep -qx 'X-Gestify-Managed=true' "$autostart"; then
    echo "Refusing to overwrite an existing autostart entry: $autostart" >&2
    exit 1
fi

if (( system )); then
    if ! command -v apt-get >/dev/null; then
        echo 'Install the system dependencies from README.md, then run with --skip-system.' >&2
        exit 1
    fi
    apt=(apt-get)
    if (( EUID != 0 )); then apt=(sudo apt-get); fi
    "${apt[@]}" install -y xdotool wmctrl libxcb-cursor0 libxcb1 libxkbcommon-x11-0 libgl1 libegl1 libportaudio2
fi

if ! command -v "$python" >/dev/null || ! "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
    echo 'Install Python 3.11 with venv support, or set GESTIFY_PYTHON to its executable.' >&2
    exit 1
fi

mkdir -p "$install_dir" "$HOME/.local/bin" "$HOME/.config/gestify"
touch "$install_dir/.gestify-install"
"$python" -m venv "$install_dir/.venv"
"$install_dir/.venv/bin/python" -m pip install -r "$source_dir/requirements.txt"
cp -R -- "$source_dir/src" "$source_dir/data" "$source_dir/assets" "$install_dir/"

cat > "$launcher" <<'EOF'
#!/bin/sh
# Managed by gestify
exec "$HOME/.local/share/gestify/.venv/bin/python" "$HOME/.local/share/gestify/src/main.py" "$@"
EOF
chmod +x "$launcher"

if (( login )); then
    mkdir -p -- "$(dirname -- "$autostart")"
    "$python" - "$launcher" "$autostart" <<'PY'
import sys
from pathlib import Path

launcher, destination = sys.argv[1:]
escaped = "".join("\\" + char if char in '\\\"`$' else char for char in launcher)
escaped = escaped.replace("\\", "\\\\").replace("%", "%%")
Path(destination).write_text(
    "[Desktop Entry]\nType=Application\nName=gestify\n"
    "Comment=Hand gesture desktop control\n"
    f'Exec="{escaped}"\n'
    "Hidden=false\nNoDisplay=false\nX-GNOME-Autostart-enabled=true\nX-Gestify-Managed=true\n",
    encoding="utf-8",
)
PY
fi

echo "✓ Installed. Launcher: $launcher"
if (( login )); then echo 'Autostart enabled for your user.'; fi
if (( start )); then exec "$launcher"; fi
