"""Health-check the actual installed version; never report a stale server as updated."""
import json,time,urllib.request
from pathlib import Path
version=(Path(__file__).resolve().parents[1]/'VERSION').read_text().strip()
for _ in range(30):
    try:
        with urllib.request.urlopen('http://127.0.0.1:18765/api/version',timeout=1) as r:actual=json.load(r)
        if actual.get('version')==version and actual.get('app')=='Cinema Viewer':break
        raise SystemExit('Un ancien serveur répond encore. Arrête-le puis relance la mise à jour.')
    except (OSError,ValueError):time.sleep(.5)
else:raise SystemExit('Le serveur n’a pas démarré. Consulte ~/Library/Application Support/Cinema Viewer/server-error.log.')
print('Serveur vérifié : '+version+' — port 18765')
