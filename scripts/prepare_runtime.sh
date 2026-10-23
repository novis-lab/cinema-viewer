#!/bin/bash
# Source from installers after changing to the application directory.
prepare_runtime() {
  local PY=''
  for CANDIDATE in python3.14 python3.13 python3.12 python3.11 python3.10 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$CANDIDATE" >/dev/null 2>&1 && "$CANDIDATE" -c 'import sys;sys.exit(sys.version_info < (3,10))' >/dev/null 2>&1; then PY="$CANDIDATE"; break; fi
  done
  if [ -z "$PY" ]; then echo 'Python 3.10 ou plus récent est nécessaire. Installe-le depuis python.org, puis relance ce fichier.'; return 1; fi
  if [ -d .venv ] && ! .venv/bin/python -c 'import sys;sys.exit(sys.version_info < (3,10))' >/dev/null 2>&1; then
    mv .venv ".venv-old-$(date +%s)"
  fi
  if [ ! -d .venv ]; then "$PY" -m venv .venv; fi
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
}
