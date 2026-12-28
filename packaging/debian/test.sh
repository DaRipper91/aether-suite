#!/usr/bin/env bash
# Run the test suite against Debian/Ubuntu's own Python, PySide6 and pyte: what the .deb runs on.
# Installs packages, so run it only in a throwaway Debian or Ubuntu container, as root:
#   podman run --rm -v "$PWD":/src:ro debian:trixie bash /src/packaging/debian/test.sh
#   podman run --rm -v "$PWD":/src:ro ubuntu:latest  bash /src/packaging/debian/test.sh
set -euo pipefail

src=$(cd "$(dirname "$0")/../.." && pwd)
[ -f /run/.containerenv ] || [ -f /.dockerenv ] || [ -n "${CI:-}" ] || { echo "not in a container" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends \
    python3-pyside6.qtcore python3-pyside6.qtgui python3-pyside6.qtwidgets python3-pyside6.qtnetwork \
    python3-pyside6.qtwebenginewidgets python3-pyside6.qttest python3-pyte python3-pytest python3-pytestqt python3-pil \
    git-core ripgrep fontconfig fonts-dejavu-core fonts-jetbrains-mono adduser

# As an ordinary user on a copy: root ignores the permissions that several tests rely on.
adduser --quiet --disabled-password --gecos "" tester
cp -a "$src" /home/tester/aether
chown -R tester:tester /home/tester/aether
cd /home/tester/aether
# A container has no GPU, no Chromium sandbox and a small /dev/shm; without these the web view test segfaults.
exec runuser -u tester -- env HOME=/home/tester QT_QPA_PLATFORM=offscreen PYTHONPATH=/home/tester/aether \
    QTWEBENGINE_DISABLE_SANDBOX=1 QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-dev-shm-usage" \
    python3 -m pytest -vv -p no:cacheprovider -o faulthandler_timeout=300 "$@"
