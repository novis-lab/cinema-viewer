#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
source scripts/prepare_runtime.sh
prepare_runtime
# Refuse a conflicting listener, without stopping anything that is not ours.
if .venv/bin/python - <<'PY'
import socket
s=socket.socket();s.settimeout(.5)
try:s.connect(('127.0.0.1',18765))
except OSError:raise SystemExit(1)
finally:s.close()
PY
then
  .venv/bin/python scripts/check_server.py
  if command -v open >/dev/null 2>&1; then open -a 'Google Chrome' 'http://127.0.0.1:18765' || open 'http://127.0.0.1:18765'; fi
  exit 0
fi
(.venv/bin/python scripts/check_server.py && { if command -v open >/dev/null 2>&1; then open -a 'Google Chrome' 'http://127.0.0.1:18765' || open 'http://127.0.0.1:18765'; fi; }) &
echo 'Cinema Viewer : http://127.0.0.1:18765 — Ctrl+C pour arrêter ce serveur manuel.'
exec .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 18765
