#!/usr/bin/env bash
# Build the Debian/Ubuntu package from the checkout, install it and start the window once.
# Installs packages, so run it only in a throwaway Debian or Ubuntu container, as root:
#   podman run --rm -v "$PWD":/src:ro debian:trixie bash /src/packaging/debian/build.sh
#   podman run --rm -v "$PWD":/src:ro ubuntu:latest  bash /src/packaging/debian/build.sh
set -euo pipefail

src=$(cd "$(dirname "$0")/../.." && pwd)
[ -f /run/.containerenv ] || [ -f /.dockerenv ] || [ -n "${CI:-}" ] || { echo "not in a container" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    build-essential devscripts equivs fakeroot git-core \
    python3-all python3-hatchling python3-build python3-installer dh-python desktop-file-utils

work=/root/work
mkdir -p "$work/aether-suite"
git config --global --add safe.directory "$src"
version=$(git -C "$src" show HEAD:pyproject.toml | sed -n 's/^version = "\(.*\)"$/\1/p')
git -C "$src" archive HEAD | tar -x -C "$work/aether-suite"
cp -r "$src/packaging/debian/debian" "$work/aether-suite/debian"
sed -i "s/^aether-suite (\\([^)]*\\))/aether-suite ($version-1)/" "$work/aether-suite/debian/changelog"

cd "$work/aether-suite"
mk-build-deps --install --tool "apt-get -y -q --no-install-recommends" debian/control
dpkg-buildpackage -us -uc -b

cd "$work"
apt-get install -y -qq --no-install-recommends ./aether-suite_*.deb

cd /root                                # outside the source tree: only the installed package imports
aether --check
QT_QPA_PLATFORM=offscreen timeout 120 python3 - <<'PY'
from PySide6.QtWidgets import QApplication

app = QApplication([])
from aether.config.settings import SettingsStore
from aether.core.bus import SignalBus
from aether.theme.tokens import Theme
from aether.ui.main_window import AetherMainWindow

settings = SettingsStore()
window = AetherMainWindow(settings, Theme(settings), SignalBus())
window.show()
app.processEvents()
window.shutdown()
print("the installed window started and shut down")
PY
