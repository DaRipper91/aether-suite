#!/bin/bash
# Smoke test an installed Mímir package as a normal (non-root) user, in a clean container.
# Needs: the package installed, util-linux (su), shadow-utils (useradd), procps (pkill).
# SRC = a checkout of this repo (for tests/fakehome.py). Used by .github/workflows/packages.yml.
set -euo pipefail
SRC="${SRC:-/src}"
id -u u >/dev/null 2>&1 || useradd -m u
cp -r "$SRC/tests" /tmp/t && chown -R u /tmp/t
su u -s /bin/bash -c '
set -euo pipefail
cd ~
echo "--- files"; for f in /usr/bin/mimir /usr/share/applications/io.github.daripper91.mimir.desktop \
  /usr/share/metainfo/io.github.daripper91.mimir.metainfo.xml /usr/share/icons/hicolor/scalable/apps/io.github.daripper91.mimir.svg \
  /usr/share/icons/hicolor/256x256/apps/io.github.daripper91.mimir.png /usr/lib/systemd/user/mimir.service; do
  if [ ! -e "$f" ]; then echo "MISSING $f"; exit 1; fi
  echo "ok  $f"
done
python3 /tmp/t/fakehome.py ~/fake >/dev/null
echo "--- scan"; mimir --home ~/fake scan > ~/scan.txt; head -4 ~/scan.txt
grep -q "Suspicious file" ~/scan.txt || { echo "scan found no flags"; exit 1; }
echo "--- open (launcher path)"
BROWSER="sh -c \"echo %s > ~/url\"" mimir --home ~/fake --port 8777 open
U=$(cat ~/url); echo "${U%%\?*}?o=<code>"
python3 - "$U" <<PY
import sys, urllib.request, http.cookiejar
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**k): return None
o=urllib.request.build_opener(NoRedir)
def st(u):
    try: return o.open(u).status
    except urllib.error.HTTPError as e: return e.code
first, again = st(sys.argv[1]), st(sys.argv[1])
print("login link:", first, " reused:", again)
if (first, again) != (303, 401):
    sys.exit(f"expected the one-time link to give 303 then 401, got {first} then {again}")
PY
echo "--- stop"; mimir stop
for i in $(seq 1 20); do pgrep -u u -f "[p]ython3 -m mimir serve" >/dev/null || break; sleep 0.25; done
if pgrep -u u -f "[p]ython3 -m mimir serve" >/dev/null; then echo "server still running after mimir stop"; exit 1; fi
echo "server stopped"
'
echo "--- unit"; grep ExecStart /usr/lib/systemd/user/mimir.service
