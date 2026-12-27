#!/bin/sh
# Install Mímir's files into a staging root. Used by both the Arch PKGBUILD and the Fedora spec,
# so the two packages always ship the same layout.
#   packaging/linux/stage.sh DESTDIR        (run from the source root)
set -eu
D="${1:?usage: stage.sh DESTDIR}"
APP=io.github.daripper91.mimir
L=packaging/linux

install -d "$D/usr/lib/mimir"
cp -r mimir "$D/usr/lib/mimir/"
find "$D/usr/lib/mimir" -name __pycache__ -type d -prune -exec rm -rf {} +
chmod -R u=rwX,go=rX "$D/usr/lib/mimir"

install -Dm755 "$L/mimir.sh"      "$D/usr/bin/mimir"
install -Dm644 "$L/mimir.service" "$D/usr/lib/systemd/user/mimir.service"
install -Dm644 "$L/$APP.desktop"  "$D/usr/share/applications/$APP.desktop"
install -Dm644 "$L/$APP.metainfo.xml" "$D/usr/share/metainfo/$APP.metainfo.xml"
install -Dm644 "$L/icons/$APP.svg" "$D/usr/share/icons/hicolor/scalable/apps/$APP.svg"
for n in 16 22 24 32 48 64 128 256 512; do
  install -Dm644 "$L/icons/png/$n.png" "$D/usr/share/icons/hicolor/${n}x${n}/apps/$APP.png"
done
install -Dm644 README.md      "$D/usr/share/doc/mimir/README.md"
install -Dm644 docs/DESIGN.md "$D/usr/share/doc/mimir/DESIGN.md"
