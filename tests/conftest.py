import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from server import db,main
from fastapi.testclient import TestClient

@pytest.fixture(autouse=True)
def isolated_db(tmp_path,monkeypatch):
    monkeypatch.setattr(db,'DATA_DIR',tmp_path)
    monkeypatch.setattr(db,'DB_PATH',tmp_path/'test.sqlite3')
    monkeypatch.setattr(db,'LEGACY_DB_PATH',tmp_path/'not-present.sqlite3')
    main.dataset.cache_clear();main.EXTENSION_CLIENTS.clear()
    db.init_db()
    yield
    main.dataset.cache_clear();main.EXTENSION_CLIENTS.clear()

@pytest.fixture
def client():
    with TestClient(main.app) as c:yield c

def video(n,title='Documentaire science espace',channel=None,duration=1800,**extra):
    from server.metadata import normalize_item
    return normalize_item({'url':f'https://www.youtube.com/watch?v=test{n:07d}','title':title,'channel':channel or f'Chaîne {n}','duration_seconds':duration,**extra})
