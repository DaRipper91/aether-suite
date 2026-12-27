#!/usr/bin/env bash
# Mímir installer — CachyOS (desktop) and Fedora Asahi (the Air). Safe to re-run.
#
#   ./install.sh --dry-run     show every step, change nothing
#   ./install.sh               venv + deps + `mimir` command + systemd user service
#   ./install.sh --no-service  skip the service (run `mimir` by hand)
set -euo pipefail

DRY=0; SERVICE=1
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --no-service) SERVICE=0 ;;
    -h|--help) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 2 ;;
  esac
done

DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
BIN="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"

say()  { printf '\033[32mᛗ\033[0m %s\n' "$*"; }
warn() { printf '\033[33m!\033[0m %s\n' "$*"; }
run()  { if [ "$DRY" = 1 ]; then printf '  [dry-run] %s\n' "$*"; else eval "$@"; fi; }

[ "$DRY" = 1 ] && say "DRY RUN — nothing will be changed"

# 1. python 3.11+ (tomllib) -----------------------------------------------------
. /etc/os-release 2>/dev/null || true
case "${ID:-}${ID_LIKE:-}" in
  *fedora*) PKG="sudo dnf install python3" ;;
  *arch*)   PKG="sudo pacman -S python" ;;
  *)        PKG="install python3 with your package manager" ;;
esac
PY="$(command -v python3 || true)"
[ -z "$PY" ] && { echo "python3 not found ($PKG)" >&2; exit 1; }
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || { echo "Python 3.11+ needed, found $("$PY" -V)" >&2; exit 1; }
"$PY" -c 'import venv' 2>/dev/null || { echo "python venv module missing ($PKG)" >&2; exit 1; }
say "machine: $(uname -n) · ${PRETTY_NAME:-unknown OS} · $(uname -m) · $("$PY" -V)"

# 2. virtualenv + deps ----------------------------------------------------------
say "virtualenv at $DIR/.venv"
[ -d "$DIR/.venv" ] || run "\"$PY\" -m venv \"$DIR/.venv\""
run "\"$DIR/.venv/bin/pip\" install -q --upgrade pip"
run "\"$DIR/.venv/bin/pip\" install -q -r \"$DIR/requirements.txt\""

# 3. `mimir` command ------------------------------------------------------------
say "command: $BIN/mimir"
run "mkdir -p \"$BIN\""
if [ "$DRY" = 1 ]; then
  printf '  [dry-run] write %s/mimir (runs %s/.venv/bin/python -m mimir "$@")\n' "$BIN" "$DIR"
else
  printf '#!/bin/sh\ncd "%s" && exec "%s/.venv/bin/python" -m mimir "$@"\n' "$DIR" "$DIR" > "$BIN/mimir"
  chmod +x "$BIN/mimir"
fi
case ":$PATH:" in *":$BIN:"*) ;; *) warn "$BIN isn't on PATH. In fish: fish_add_path ~/.local/bin" ;; esac

# 4. read-only check before anything serves -------------------------------------
say "read-only scan of this machine:"
if [ "$DRY" = 1 ]; then
  printf '  [dry-run] %s/.venv/bin/python -m mimir scan\n' "$DIR"
else
  (cd "$DIR" && "$DIR/.venv/bin/python" -m mimir scan) || warn "scan failed — see the error above"
fi

# 5. systemd user service -------------------------------------------------------
if [ "$SERVICE" = 1 ]; then
  if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
    say "systemd user service: mimir.service (127.0.0.1:8766)"
    run "mkdir -p \"$UNIT_DIR\""
    run "sed \"s#MIMIR_DIR#$DIR#g\" \"$DIR/systemd/mimir.service\" > \"$UNIT_DIR/mimir.service\""
    run "systemctl --user daemon-reload"
    run "systemctl --user enable --now mimir.service"
  else
    warn "no systemd user session; run \`mimir\` by hand"
  fi
fi

say "login URL: run  mimir token  (then open it in a browser on this machine)"
say "done"
