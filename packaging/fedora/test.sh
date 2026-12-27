#!/usr/bin/env bash
# Run the test suite against Fedora's own Python, PySide6 and pyte: what the RPM runs on.
# Installs packages, so run it only in a throwaway Fedora container, as root:
#   podman run --rm --security-opt label=disable -v "$PWD":/src:ro fedora:latest bash /src/packaging/fedora/test.sh
set -euo pipefail

src=$(cd "$(dirname "$0")/../.." && pwd)
[ -f /run/.containerenv ] || [ -f /.dockerenv ] || [ -n "${CI:-}" ] || { echo "not in a container" >&2; exit 1; }

dnf -y -q install python3-pyside6 python3-pyte python3-pytest python3-pytest-qt python3-pillow \
    qt6-qtwebengine git-core ripgrep fontconfig dejavu-sans-fonts jetbrains-mono-fonts util-linux shadow-utils

# As an ordinary user on a copy: root ignores the permissions that several tests rely on.
useradd --create-home tester
cp -a "$src" /home/tester/aether
chown -R tester:tester /home/tester/aether
cd /home/tester/aether
# A container has no GPU, no Chromium sandbox and a small /dev/shm; without these the web view test segfaults.
exec runuser -u tester -- env HOME=/home/tester QT_QPA_PLATFORM=offscreen PYTHONPATH=/home/tester/aether \
    QTWEBENGINE_DISABLE_SANDBOX=1 QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-dev-shm-usage" \
    python3 -m pytest -vv -p no:cacheprovider -o faulthandler_timeout=300 "$@"
