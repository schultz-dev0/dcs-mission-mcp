#!/usr/bin/env bash
# Sets up DCS Mission Builder from this folder and adds it to your app menu, then opens the setup window.
# Run it again after `git pull` to update.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"

if ! command -v uv >/dev/null 2>&1; then
    echo "DCS Mission Builder needs uv, a small tool that installs its Python parts. Install it with:"
    echo
    echo "    curl -LsSf https://astral.sh/uv/install.sh | sh"
    echo
    echo "then open a new terminal and run ./install-linux.sh again."
    exit 1
fi

cd "$here"
uv sync --frozen

apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$apps"
cat > "$apps/dcs-mission-builder.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=DCS Mission Builder
Comment=Set up the free AI mission builder for DCS World
Exec="$here/.venv/bin/dcs-mission-builder"
Icon=$here/assets/icon.svg
Terminal=false
Categories=Game;Utility;
EOF
update-desktop-database "$apps" >/dev/null 2>&1 || true

echo "DCS Mission Builder is in your app menu. Opening the setup window..."
nohup "$here/.venv/bin/dcs-mission-builder" >/dev/null 2>&1 &
