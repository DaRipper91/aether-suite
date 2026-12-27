#!/usr/bin/env bash
# Build the Arch package from the checkout, install it and start the window once.
# Installs packages, so run it only in a throwaway Arch container, as root:
#   docker run --rm -v "$PWD":/src:ro archlinux:latest bash /src/packaging/arch/build.sh
set -euo pipefail

src=$(cd "$(dirname "$0")/../.." && pwd)
[ -f /run/.containerenv ] || [ -f /.dockerenv ] || [ -n "${CI:-}" ] || { echo "not in a container" >&2; exit 1; }

pacman -Syu --noconfirm --needed --noprogressbar base-devel git pyside6 python-pyte python-build \
    python-installer python-hatchling desktop-file-utils hicolor-icon-theme >/dev/null

useradd --create-home builder          # makepkg refuses to run as root
work=/home/builder/work
mkdir -p "$work"
cp "$src/packaging/arch/PKGBUILD" "$work/"
version=$(sed -n 's/^pkgver=//p' "$work/PKGBUILD")
# makepkg takes a file that is already beside the PKGBUILD instead of downloading the tag.
git config --global --add safe.directory '*'
git -C "$src" archive --format=tar.gz --prefix="Aether-$version/" -o "$work/aether-$version.tar.gz" HEAD
chown -R builder:builder "$work"
(cd "$work" && runuser -u builder -- makepkg --noconfirm)
pacman -U --noconfirm --noprogressbar "$work"/*.pkg.tar.*

cd /home/builder                        # outside the source tree: only the installed package imports
aether --check
QT_QPA_PLATFORM=offscreen timeout 120 runuser -u builder -- python - <<'PY'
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
