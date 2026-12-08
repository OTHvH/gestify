#!/usr/bin/env bash
set -euo pipefail

install_dir="$HOME/.local/share/gestify"
launcher="$HOME/.local/bin/gestify"
autostart="$HOME/.config/autostart/gestify.desktop"

if [[ ! -L "$install_dir" && -f "$install_dir/.gestify-install" ]]; then
    rm -rf -- "$install_dir"
fi
if [[ -f "$launcher" ]] && grep -qx '# Managed by gestify' "$launcher"; then
    rm -- "$launcher"
fi
if [[ -f "$autostart" ]] && grep -qx 'X-Gestify-Managed=true' "$autostart"; then
    rm -- "$autostart"
fi
echo 'gestify uninstalled. Your preferences and landmark model cache were kept in ~/.config/gestify/.'
