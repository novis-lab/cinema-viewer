from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .metadata import normalize_item
from .publication import merge_publication
from .preferences import apply_personal_defaults

ROOT = Path(__file__).resolve().parents[1]
LEGACY_DB_PATH = ROOT / 'data' / 'cinema_viewer.sqlite3'

def _default_data_dir() -> Path:
    if os.environ.get('CINEMA_VIEWER_DATA_DIR'):
        return Path(os.environ['CINEMA_VIEWER_DATA_DIR']).expanduser()
    if sys.platform == 'darwin':
        return Path.home() / 'Library' / 'Application Support' / 'Cinema Viewer'
    return Path.home() / '.cinema-viewer'

DATA_DIR = _default_data_dir()
DB_PATH = DATA_DIR / 'cinema_viewer.sqlite3'
SCHEMA = '''
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS videos (
 id INTEGER PRIMARY KEY AUTOINCREMENT, youtube_id TEXT, url TEXT UNIQUE NOT NULL,
 title TEXT NOT NULL, channel TEXT DEFAULT '', thumbnail TEXT DEFAULT '', duration_seconds INTEGER,
 source TEXT NOT NULL DEFAULT 'candidate', first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
 watched_at TEXT, watched_seconds REAL DEFAULT 0, total_seconds REAL DEFAULT 0,
 is_film INTEGER DEFAULT 0, film_title TEXT DEFAULT '', trailer_url TEXT DEFAULT '', metadata_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_videos_source ON videos(source);
CREATE INDEX IF NOT EXISTS idx_videos_last_seen ON videos(last_seen);
CREATE INDEX IF NOT EXISTS idx_videos_watched_at ON videos(watched_at);
CREATE TABLE IF NOT EXISTS feedback (
 id INTEGER PRIMARY KEY AUTOINCREMENT, video_url TEXT NOT NULL, action TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_url ON feedback(video_url);
CREATE TABLE IF NOT EXISTS sessions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, session_date TEXT NOT NULL, mood TEXT NOT NULL,
 created_at TEXT NOT NULL, target_minutes INTEGER NOT NULL DEFAULT 100, items_json TEXT NOT NULL,
 UNIQUE(session_date,mood)
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs (
 id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,payload_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending',created_at TEXT NOT NULL,updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS playback (
 video_url TEXT PRIMARY KEY, item_url TEXT NOT NULL, position_seconds REAL NOT NULL DEFAULT 0,
 duration_seconds REAL NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0,
 origin TEXT NOT NULL DEFAULT 'cinema', client_at INTEGER NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_playback_updated ON playback(updated_at DESC);
CREATE TABLE IF NOT EXISTS resume_hidden (video_url TEXT PRIMARY KEY, hidden_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS viewer_state (id INTEGER PRIMARY KEY CHECK(id=1), data_json TEXT NOT NULL, client_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS discovery_results (
 request_id TEXT NOT NULL, video_url TEXT NOT NULL, PRIMARY KEY(request_id,video_url)
);
CREATE TABLE IF NOT EXISTS schedule_runs (
 occurrence TEXT PRIMARY KEY, local_slot TEXT NOT NULL, request_id TEXT NOT NULL, created_at TEXT NOT NULL
);
'''
DEFAULTS = {
    'evening_hour': '20', 'evening_minute': '30', 'target_minutes': '105',
    'exploration': '0.22', 'max_items': '8', 'auto_discovery': '1', 'preview_enabled': '0',
    'duration_filter': 'any', 'accessibility': '{}', 'taste': '{}', '_revision': '0',
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=20)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=20000')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def touch(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT INTO settings(key,value) VALUES('_revision','1') ON CONFLICT(key) DO UPDATE SET value=CAST(value AS INTEGER)+1")
    conn.execute('DELETE FROM sessions')


def backup_database(prefix: str = 'before-v5') -> Path | None:
    if not DB_PATH.exists():
        return None
    folder = DATA_DIR / 'backups'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{prefix}-{datetime.now():%Y%m%d-%H%M%S}.sqlite3'
    with sqlite3.connect(DB_PATH) as src, sqlite3.connect(path) as dest:
        src.backup(dest)
    return path


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not DB_PATH.exists() and LEGACY_DB_PATH.exists():
        with sqlite3.connect(LEGACY_DB_PATH) as src, sqlite3.connect(DB_PATH) as dst:
            src.backup(dst)
    existed = DB_PATH.exists()
    if existed:
        with connect() as conn:
            has_settings = conn.execute("SELECT 1 FROM sqlite_master WHERE name='settings'").fetchone()
            marker = conn.execute("SELECT value FROM settings WHERE key='_v8_migration'").fetchone() if has_settings else None
            count_existing = conn.execute('SELECT COUNT(*) FROM videos').fetchone()[0] if has_settings else 0
        if not marker and count_existing:
            backup_database('before-v8')
    with connect() as conn:
        conn.executescript(SCHEMA)
        old = conn.execute("SELECT value FROM settings WHERE key='schema_version'").fetchone()
        migrate = old is None or int(old[0]) < 5
        count = conn.execute('SELECT COUNT(*) FROM videos').fetchone()[0]
        migrate_personal = not conn.execute("SELECT 1 FROM settings WHERE key='_personal_taste_v51'").fetchone()
    if existed and count:
        if migrate:
            backup_database()
        elif migrate_personal:
            backup_database('before-v5.1')
    with connect() as conn:
        conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('_v7_migration','1')")
        for k, v in DEFAULTS.items():
            conn.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (k, v))
        if migrate:
            # Consolidate legacy /watch tracking variants before enforcing canonical URLs.
            # Watch evidence, feedback and the best title survive; the backup precedes this.
            groups: dict[str, list[dict[str, Any]]] = {}
            for item in rows_to_dict(conn.execute('SELECT * FROM videos').fetchall()):
                clean = normalize_item(item)
                if clean:
                    groups.setdefault(clean['url'], []).append({**item, **clean})
            for url, group in groups.items():
                group.sort(key=lambda v: (bool(v.get('watched_at')), v['source'] == 'history', bool(v['title'])), reverse=True)
                keep = dict(group[0])
                for other in group[1:]:
                    for field in ('title', 'channel', 'thumbnail', 'duration_seconds', 'film_title', 'trailer_url'):
                        if not keep.get(field) and other.get(field):
                            keep[field] = other[field]
                    keep['metadata'] = {**other['metadata'], **keep['metadata']}
                keep['first_seen'] = min(v['first_seen'] for v in group)
                keep['last_seen'] = max(v['last_seen'] for v in group)
                keep['watched_at'] = max((v['watched_at'] for v in group if v.get('watched_at')), default=None)
                keep['watched_seconds'] = max(safe_float(v.get('watched_seconds')) for v in group)
                keep['total_seconds'] = max(safe_float(v.get('total_seconds')) for v in group)
                keep = normalize_item(keep) or keep
                for other in group:
                    old_url = conn.execute('SELECT url FROM videos WHERE id=?', (other['id'],)).fetchone()[0]
                    conn.execute('UPDATE feedback SET video_url=? WHERE video_url=?', (url, old_url))
                    if other['id'] != keep['id']:
                        conn.execute('DELETE FROM videos WHERE id=?', (other['id'],))
                conn.execute('''UPDATE videos SET url=?,youtube_id=?,title=?,channel=?,thumbnail=?,duration_seconds=?,
                    first_seen=?,last_seen=?,watched_at=?,watched_seconds=?,total_seconds=?,is_film=?,
                    film_title=?,trailer_url=?,metadata_json=? WHERE id=?''', (
                    url,keep['youtube_id'],keep['title'],keep['channel'],keep['thumbnail'],keep['duration_seconds'],
                    keep['first_seen'],keep['last_seen'],keep['watched_at'],keep['watched_seconds'],keep['total_seconds'],
                    keep['is_film'],keep['film_title'],keep['trailer_url'],json.dumps(keep['metadata'],ensure_ascii=False),keep['id']))
            conn.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE status IN ('pending','working')", (now_iso(),))
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('schema_version','5')")
            conn.execute("UPDATE settings SET value='8' WHERE key='max_items'")
            touch(conn)
        # No video/feedback rows are changed by this patch. Explicit preferences
        # override passive history; subsequent edits are never overwritten.
        if migrate_personal:
            row = conn.execute("SELECT value FROM settings WHERE key='taste'").fetchone()
            try:
                taste = json.loads(row[0]) if row else {}
            except (ValueError, TypeError):
                taste = {}
            taste = apply_personal_defaults(taste)
            conn.execute("UPDATE settings SET value=? WHERE key='taste'", (json.dumps(taste, ensure_ascii=False),))
            conn.execute("UPDATE settings SET value='0' WHERE key='preview_enabled'")
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('_personal_taste_v51','1')")
            touch(conn)
        if not conn.execute("SELECT 1 FROM settings WHERE key='_v6_migration'").fetchone():
            old_settings = {r['key']: r['value'] for r in conn.execute('SELECT * FROM settings')}
            slot = f"{int(old_settings.get('evening_hour', 20)):02}:{int(old_settings.get('evening_minute', 30)):02}"
            for key, value in {'search_times': json.dumps([slot]), 'schedule_catch_up': '1', '_v6_migration': '1'}.items():
                conn.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', (key,value))
            # Broad interview filtering is editable and only seeded on this migration.
            taste = json.loads(old_settings.get('taste', '{}'))
            taste.setdefault('avoid_long_interviews', True)
            conn.execute("UPDATE settings SET value=? WHERE key='taste'", (json.dumps(taste, ensure_ascii=False),))
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('schema_version','6')")
            conn.execute("UPDATE settings SET value='0' WHERE key='preview_enabled'")
            touch(conn)

        if not conn.execute("SELECT 1 FROM settings WHERE key='_v8_migration'").fetchone():
            # Stop old favourite-channel searches once, without touching watch history,
            # feedback, titles, playback or the user's scheduled times.
            conn.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE kind IN ('youtube_search','home_scan') AND status IN ('pending','working')", (now_iso(),))
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('discovery_intent','{}')")
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('_v8_migration','1')")
        conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('schema_version','8')")


def get_settings() -> dict[str, str]:
    with connect() as conn:
        return {r['key']: r['value'] for r in conn.execute('SELECT key,value FROM settings')}


def set_settings(values: dict[str, Any]) -> None:
    with connect() as conn:
        for k, v in values.items():
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, str(v)))
        touch(conn)


def rows_to_dict(rows: Iterable[sqlite3.Row]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['metadata'] = json.loads(d.pop('metadata_json', '{}') or '{}')
        except (ValueError, TypeError):
            d['metadata'] = {}
        out.append(d)
    return out


def safe_float(value: Any) -> float:
    try:
        n = float(value or 0)
        return min(86400, max(0, n)) if n == n else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _upsert(conn: sqlite3.Connection, item: dict[str, Any], source: str, now: str, metadata_only: bool = False) -> bool:
    clean = normalize_item(item)
    if clean is None:
        return False
    existing = conn.execute('SELECT * FROM videos WHERE url=?', (clean['url'],)).fetchone()
    if not existing and clean['youtube_id']:
        existing = conn.execute('SELECT * FROM videos WHERE youtube_id=? ORDER BY source DESC LIMIT 1', (clean['youtube_id'],)).fetchone()
    if metadata_only and not existing:
        return False
    if existing:
        old = rows_to_dict([existing])[0]
        merged = {**old, **clean}
        merged['metadata'] = merge_publication(old['metadata'], clean['metadata'])
        for key in ('title', 'channel', 'thumbnail', 'duration_seconds', 'film_title', 'trailer_url'):
            if not clean.get(key):
                merged[key] = old.get(key)
        # Reclassify with the merged, trusted metadata. A bad scrape cannot erase a good title.
        merged = normalize_item(merged) or merged
        meta = merged['metadata']
        if merged['title']:
            meta.pop('metadata_unavailable', None)
        watched_at = old['watched_at'] if metadata_only else (item.get('watched_at') or old['watched_at'])
        watched_seconds = old['watched_seconds'] if metadata_only else max(safe_float(old['watched_seconds']), safe_float(item.get('watched_seconds')))
        total_seconds = old['total_seconds'] if metadata_only else max(safe_float(old['total_seconds']), safe_float(item.get('total_seconds')))
        final_source = old['source'] if metadata_only or source != 'history' else 'history'
        if old['url'] != merged['url']:
            conn.execute('UPDATE feedback SET video_url=? WHERE video_url=?', (merged['url'], old['url']))
        conn.execute('''UPDATE videos SET url=?,youtube_id=?,title=?,channel=?,thumbnail=?,duration_seconds=?,
            source=?,last_seen=?,watched_at=?,watched_seconds=?,total_seconds=?,is_film=?,film_title=?,trailer_url=?,metadata_json=? WHERE id=?''', (
            merged['url'], merged['youtube_id'], merged['title'], merged['channel'], merged['thumbnail'], merged['duration_seconds'],
            final_source, old['last_seen'] if metadata_only else now, watched_at, watched_seconds, total_seconds,
            merged['is_film'], merged['film_title'], merged['trailer_url'], json.dumps(meta, ensure_ascii=False), old['id']))
    else:
        conn.execute('''INSERT INTO videos(youtube_id,url,title,channel,thumbnail,duration_seconds,source,first_seen,last_seen,
            watched_at,watched_seconds,total_seconds,is_film,film_title,trailer_url,metadata_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
            clean['youtube_id'], clean['url'], clean['title'], clean['channel'], clean['thumbnail'], clean['duration_seconds'],
            source, now, now, item.get('watched_at'), safe_float(item.get('watched_seconds')), safe_float(item.get('total_seconds')),
            clean['is_film'], clean['film_title'], clean['trailer_url'], json.dumps(clean['metadata'], ensure_ascii=False)))
    return True


def upsert_videos(items: list[dict[str, Any]], source: str, now: str, metadata_only: bool = False) -> int:
    with connect() as conn:
        count = sum(_upsert(conn, item, source, now, metadata_only) for item in items)
        if count:
            touch(conn)
    return count


def upsert_video(item: dict[str, Any], source: str, now: str) -> None:
    upsert_videos([item], source, now)


def replace_imported_history(items: list[dict[str, Any]], now: str, limit: int = 3000) -> tuple[int, int]:
    with connect() as conn:
        # Keep metadata already repaired since the previous snapshot.
        previous = {v['youtube_id']: v for v in rows_to_dict(conn.execute("SELECT * FROM videos WHERE source='history'"))}
        conn.execute("DELETE FROM videos WHERE source='history' AND watched_at IS NULL AND json_extract(metadata_json,'$.imported_from_history')=1")
        unique: set[str] = set()
        count = 0
        for rank, item in enumerate(items):
            clean = normalize_item(item)
            if not clean or clean['url'] in unique:
                continue
            if len(unique) >= limit:
                break
            unique.add(clean['url'])
            old = previous.get(clean['youtube_id'])
            if old and not clean['title'] and old['title']:
                clean['title'] = old['title']
                clean['metadata'] = {**clean['metadata'], **old['metadata']}
            clean['metadata'].update(imported_from_history=True, approximate_date=True, history_rank=rank)
            # Browser history gives ordering, not an exact playback timestamp.
            clean.pop('watched_at', None)
            count += _upsert(conn, clean, 'history', now)
        total = conn.execute("SELECT COUNT(*) FROM videos WHERE source='history'").fetchone()[0]
        touch(conn)
    return count, int(total)
