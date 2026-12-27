#!/bin/sh
# /usr/bin/mimir — runs the packaged Mímir from /usr/lib/mimir with the system Python.
export PYTHONPATH="/usr/lib/mimir${PYTHONPATH:+:$PYTHONPATH}"
exec /usr/bin/python3 -P -m mimir "$@"
