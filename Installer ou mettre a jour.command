#!/bin/bash
set -euo pipefail
trap 'echo; echo "Installation interrompue. Lis le message ci-dessus : aucune base personnelle n’a été supprimée."; read -r -p "Entrée pour fermer… " _ || true' ERR
SRC="$(cd "$(dirname "$0")" && pwd)"
TARGET="$HOME/Applications/Cinema Viewer"
DATA="$HOME/Library/Application Support/Cinema Viewer"
PLIST="$HOME/Library/LaunchAgents/fr.cinemaviewer.local.plist"
if [ "$(uname -s)" != Darwin ]; then echo 'Pour Linux, utilise start.command. Cet installateur est destiné à macOS.'; exit 1; fi
mkdir -p "$TARGET" "$DATA" "$HOME/Library/LaunchAgents"
# Stop only our registered service. Never kill an unrelated process using this port.
launchctl bootout "gui/$(id -u)/fr.cinemaviewer.local" >/dev/null 2>&1 || launchctl unload "$PLIST" >/dev/null 2>&1 || true
sleep 1
if /usr/sbin/lsof -nP -iTCP:18765 -sTCP:LISTEN >/dev/null 2>&1; then
  echo 'Le port 18765 est encore utilisé. Ferme l’ancien serveur Cinema Viewer (Ctrl+C dans son Terminal), puis relance cet installateur.'
  echo 'Aucun autre programme ne sera arrêté automatiquement.'
  read -r -p 'Entrée pour fermer… ' _ || true; exit 1
fi
if [ "$SRC" != "$TARGET" ]; then
  rsync -a --delete --exclude '.venv*' --exclude 'data' --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' "$SRC/" "$TARGET/"
fi
cd "$TARGET"
source scripts/prepare_runtime.sh
prepare_runtime
# Use SQLite backup, including a potential WAL, instead of copying a live DB file.
.venv/bin/python - "$SRC" "$TARGET" "$DATA" <<'PY'
import sys,sqlite3
from pathlib import Path
src,target,data=map(Path,sys.argv[1:]);dest=data/'cinema_viewer.sqlite3'
if not dest.exists():
    for candidate in (target/'data/cinema_viewer.sqlite3',src/'data/cinema_viewer.sqlite3'):
        if candidate.exists():
            with sqlite3.connect(candidate) as a,sqlite3.connect(dest) as b:a.backup(b)
            print('Ancienne base copiée sans supprimer l’original.');break
from server.db import init_db
init_db()
PY
.venv/bin/python - "$TARGET" "$DATA" "$PLIST" <<'PY'
import sys,plistlib
from pathlib import Path
target,data,plist=map(Path,sys.argv[1:])
conf={'Label':'fr.cinemaviewer.local','ProgramArguments':[str(target/'.venv/bin/python'),'-m','uvicorn','server.main:app','--host','127.0.0.1','--port','18765'],'WorkingDirectory':str(target),'RunAtLoad':True,'KeepAlive':True,'ThrottleInterval':10,'EnvironmentVariables':{'CINEMA_VIEWER_DATA_DIR':str(data)},'StandardOutPath':str(data/'server.log'),'StandardErrorPath':str(data/'server-error.log')}
with plist.open('wb') as f:plistlib.dump(conf,f)
PY
launchctl bootstrap "gui/$(id -u)" "$PLIST" || launchctl load "$PLIST"
.venv/bin/python scripts/check_server.py
printf '\nCinema Viewer V8 est prêt. Clic ou Entrée pour regarder, survol sans lecture.\nDonnées conservées : %s\n\nRecharge l’extension dans chrome://extensions, puis les onglets YouTube ouverts.\nDossier fixe de l’extension : %s/extension\n' "$DATA" "$TARGET"
open -a 'Google Chrome' 'http://127.0.0.1:18765' || open 'http://127.0.0.1:18765'
