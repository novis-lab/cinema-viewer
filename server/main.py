from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote_plus

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .db import DB_PATH, _upsert, connect, get_settings, init_db, now_iso, replace_imported_history, rows_to_dict, set_settings, safe_float, touch, upsert_video, upsert_videos
from .metadata import LABELS, clean_title, canonical_url, normalize_item
from .recommender import FILM_FILTERS, VIDEO_FILTERS, build_profile, make_session, matches, enriched_info
from .preferences import excluded_by_taste, channel_key
from .publication import publication, merge_publication
from .discovery import Intent, MOODS, intent_from_payload, validate_intent, plan_queries, matches_categories, known_channels
from .personal_library import router as library_router, decorate, Checkpoint, checkpoint
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
APP_VERSION = '0.8.0'
app = FastAPI(title='Cinema Viewer', version=APP_VERSION)
LOCAL_ORIGINS = {'http://127.0.0.1:18765', 'http://localhost:18765', 'http://testserver'}


def allowed_origin(origin: str | None) -> bool:
    return not origin or origin in LOCAL_ORIGINS or bool(re.fullmatch(r'chrome-extension://[a-p]{32}', origin))

app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', 'testserver'])
app.add_middleware(CORSMiddleware, allow_origins=list(LOCAL_ORIGINS), allow_origin_regex=r'chrome-extension://[a-p]{32}', allow_methods=['GET', 'POST'], allow_headers=['Content-Type'])

@app.middleware('http')
async def guard_local(request: Request, call_next):
    if request.url.path.startswith('/api/') and not allowed_origin(request.headers.get('origin')):
        return JSONResponse({'detail': 'Origine non autorisée.'}, status_code=403)
    if request.method == 'POST' and 'application/json' not in request.headers.get('content-type', ''):
        return JSONResponse({'detail': 'JSON requis.'}, status_code=415)
    try:
        if int(request.headers.get('content-length', '0')) > 25 * 1024 * 1024:
            return JSONResponse({'detail': 'Import trop volumineux.'}, status_code=413)
    except ValueError:
        return JSONResponse({'detail': 'Content-Length invalide.'}, status_code=400)
    response = await call_next(request)
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    if request.url.path.startswith(('/api/', '/assets/')):
        response.headers['Cache-Control'] = 'no-store'
    return response

EXTENSION_CLIENTS: dict[WebSocket, str] = {}


def extension_connected() -> bool:
    return any(v.startswith('0.8.') for v in EXTENSION_CLIENTS.values())


async def notify_extension(message: str = 'jobs_available') -> None:
    for ws in list(EXTENSION_CLIENTS):
        try:
            await ws.send_json({'type': message})
        except Exception:
            EXTENSION_CLIENTS.pop(ws, None)


@app.websocket('/ws/extension')
async def extension_socket(ws: WebSocket):
    if not allowed_origin(ws.headers.get('origin')):
        await ws.close(code=1008)
        return
    await ws.accept()
    EXTENSION_CLIENTS[ws] = ''
    try:
        while True:
            msg = await ws.receive_text()
            if msg == 'ping':
                await ws.send_json({'type': 'pong'})
            else:
                try:
                    obj = json.loads(msg)
                    if obj.get('type') == 'hello':
                        EXTENSION_CLIENTS[ws] = str(obj.get('version', ''))[:30]
                        await ws.send_json({'type': 'jobs_available'})
                except ValueError:
                    pass
    except WebSocketDisconnect:
        pass
    finally:
        EXTENSION_CLIENTS.pop(ws, None)


@app.on_event('startup')
def startup():
    init_db()


class BulkPayload(BaseModel):
    items: list[dict[str, Any]] = Field(max_length=6000)

class FeedbackPayload(BaseModel):
    url: str
    action: str

class SessionPayload(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=6)
    moods: list[str] = Field(default_factory=list, max_length=3)
    query: str = Field(default='', max_length=200)
    new_channels_only: bool = False
    request_id: str = Field(default='', max_length=32, pattern=r'^[a-zA-Z0-9_-]*$')
    order_by: Literal['recommended', 'newest'] = 'recommended'
    published_within: Literal[0, 7, 30] = 0
    mode: Literal['videos', 'films', 'saved'] = 'videos'
    category: str = 'all'
    mood: str = 'auto'
    duration_filter: Literal['any', 'short', 'medium', 'long'] | None = None
    exclude: list[str] = Field(default_factory=list, max_length=1000)
    nonce: str = Field(default='', max_length=80)
    force: bool = False

class DiscoveryPayload(SessionPayload):
    persist_intent: bool = True

class SearchResultPayload(BaseModel):
    job_id: int
    request_id: str = ''
    items: list[dict[str, Any]] = Field(max_length=200)

class RepairPayload(BaseModel):
    scope: Literal['titles', 'dates'] = 'titles'
    limit: int = Field(default=30, ge=1, le=3000)
    retry: bool = False

class RepairResultPayload(BulkPayload):
    job_id: int
    failed_ids: list[str] = Field(default_factory=list, max_length=40)

class JobFail(BaseModel):
    job_id: int
    error: str = Field(max_length=1000)

class CancelPayload(BaseModel):
    request_id: str

class FilmPayload(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    year: int | None = None
    note: str = ''

class TrailerResult(BaseModel):
    job_id: int
    film_title: str
    trailer_url: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    thumbnail: str = ''
    duration_seconds: int | None = Field(default=None,ge=1,le=86400)

class CorrectionPayload(BaseModel):
    url: str
    categories: list[str] = Field(default_factory=list, max_length=18)
    content_type: Literal['video', 'film'] = 'video'
    format: Literal['video', 'documentary', 'trailer'] = 'video'


def public_settings(s: dict[str, str]) -> dict[str, Any]:
    out = {k: v for k, v in s.items() if not k.startswith('_') and k != 'schema_version'}
    try:
        out['search_times'] = json.loads(s.get('search_times', '[]'))
    except ValueError:
        out['search_times'] = []
    try:
        out['discovery_intent'] = json.loads(s.get('discovery_intent', '{}'))
    except ValueError:
        out['discovery_intent'] = {}
    out['preview_enabled'] = '0'
    out['playback_mode'] = 'explicit_click'
    try:
        out['accessibility'] = json.loads(s.get('accessibility', '{}'))
    except ValueError:
        out['accessibility'] = {}
    try:
        out['taste'] = json.loads(s.get('taste', '{}'))
    except ValueError:
        out['taste'] = {}
    return out


@lru_cache(maxsize=2)
def dataset(revision: str):
    with connect() as conn:
        hist = rows_to_dict(conn.execute("SELECT * FROM videos WHERE source='history' ORDER BY COALESCE(watched_at,last_seen) DESC"))
        cands = rows_to_dict(conn.execute("SELECT * FROM videos WHERE source='candidate' ORDER BY last_seen DESC LIMIT 12000"))
        feedback = [dict(r) for r in conn.execute('SELECT * FROM feedback ORDER BY id')]
    settings = get_settings()
    try:
        taste = json.loads(settings.get('taste', '{}'))
    except ValueError:
        taste = {}
    return hist, cands, feedback, build_profile(hist, feedback, cands, taste), taste


def data():
    return dataset(get_settings().get('_revision', '0'))


def brief_profile(prof: dict[str, Any]) -> dict[str, Any]:
    return {k: prof[k] for k in ['history_count', 'usable_history_count', 'feedback_count', 'top_channels', 'categories']}


@app.get('/api/health')
def health():
    return {'ok': True, 'version': APP_VERSION, 'extension_connected': extension_connected(), 'extension_outdated': bool(EXTENSION_CLIENTS) and not extension_connected(), 'time': now_iso()}

@app.get('/api/version')
def version():
    return {'app': 'Cinema Viewer', 'version': APP_VERSION}

@app.get('/api/bootstrap')
def bootstrap():
    return {'health': health(), 'settings': public_settings(get_settings()), 'profile': brief_profile(data()[3]), 'diagnostics': diagnostics(), 'video_filters': VIDEO_FILTERS, 'film_filters': FILM_FILTERS, 'labels': LABELS, 'moods': MOODS}

@app.get('/api/diagnostics')
def diagnostics():
    with connect() as conn:
        row = conn.execute("""SELECT COUNT(*) AS total,
            SUM(CASE WHEN title='' THEN 1 ELSE 0 END) AS missing_titles,
            SUM(CASE WHEN source='history' THEN 1 ELSE 0 END) AS history,
            SUM(CASE WHEN source='candidate' AND title<>'' THEN 1 ELSE 0 END) AS usable_candidates,
            SUM(CASE WHEN json_extract(metadata_json,'$.metadata_unavailable')=1 THEN 1 ELSE 0 END) AS unavailable
            FROM videos""").fetchone()
        active = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('pending','working')").fetchone()[0]
    return {**{k: int(row[k] or 0) for k in row.keys()}, 'active_jobs': active}

@app.post('/api/import/history')
def import_history(payload: BulkPayload):
    n, total = replace_imported_history(payload.items, now_iso())
    return {'ok': True, 'imported': n, 'total_history': total, 'snapshot_limit': 3000}

@app.post('/api/import/history/replace')
def replace_history(payload: BulkPayload):
    return import_history(payload)

@app.post('/api/import/candidates')
def import_candidates(payload: BulkPayload):
    return {'ok': True, 'imported': upsert_videos(payload.items[:5000], 'candidate', now_iso())}

@app.post('/api/watch')
def watch_event(item: dict[str, Any]):
    if 'position_seconds' in item and not item.get('preview'):
        try:
            return checkpoint(Checkpoint(item=item, position_seconds=item.get('position_seconds',0),
                duration_seconds=item.get('total_seconds') or 0, played_seconds=item.get('watched_seconds') or 0,
                ended=bool(item.get('ended')), origin='youtube', client_at=item.get('client_at',0)))
        except ValidationError:
            raise HTTPException(400, 'Position de lecture invalide.')
    # A preview, a seek position or opening a player is not a completed watch.
    if item.get('preview') or safe_float(item.get('watched_seconds')) < 10:
        return {'ok': True, 'recorded': False}
    item['watched_at'] = now_iso()
    recorded = upsert_videos([item], 'history', now_iso())
    return {'ok': True, 'recorded': bool(recorded)}

@app.post('/api/feedback')
def feedback(payload: FeedbackPayload):
    allowed = {'love', 'like', 'meh', 'dislike', 'neutral', 'seen', 'unseen', 'later', 'save', 'unsave', 'not_today'}
    url = canonical_url(payload.url)
    if payload.action not in allowed or not url:
        raise HTTPException(400, 'Retour invalide.')
    with connect() as conn:
        conn.execute('INSERT INTO feedback(video_url,action,created_at) VALUES(?,?,?)', (url, payload.action, now_iso()))
        touch(conn)
    return {'ok': True}

@app.get('/api/profile')
def profile():
    return brief_profile(data()[3])

@app.get('/api/library')
def library(limit: int = 100):
    with connect() as conn:
        return rows_to_dict(conn.execute('SELECT * FROM videos ORDER BY last_seen DESC LIMIT ?', (max(1, min(limit, 500)),)))


def resolve_selection(p: SessionPayload) -> tuple[str, str]:
    mode, category = p.mode, p.category
    if p.mood != 'auto' and category == 'all':
        category = {'learn': 'science', 'horror': 'mystery', 'surprise': 'all', 'cinema': 'all'}.get(p.mood, p.mood)
        if p.mood == 'cinema':
            mode = 'films'
    allowed = FILM_FILTERS if mode == 'films' else VIDEO_FILTERS
    if category not in allowed:
        raise HTTPException(400, 'Catégorie inconnue.')
    if mode != 'saved':
        try:
            validate_intent(Intent(mode=mode, categories=p.categories, moods=p.moods))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    return mode, category

@app.get('/api/session')
def get_session(mode: str = 'videos', category: str = 'all', mood: str = 'auto'):
    if mode not in {'videos', 'films', 'saved'}:
        raise HTTPException(400, 'Mode inconnu.')
    return generate_session(SessionPayload(mode=mode, category=category, mood=mood))

@app.post('/api/session/generate')
def generate_session(payload: SessionPayload):
    mode, category = resolve_selection(payload)
    settings = get_settings()
    hist, cands, fbs, prof, taste = data()
    if payload.request_id:
        with connect() as conn:
            result_urls = {r[0] for r in conn.execute('SELECT video_url FROM discovery_results WHERE request_id=?', (payload.request_id,))}
        cands = [v for v in cands if v['url'] in result_urls]
    items, _ = make_session(cands, hist, fbs, max_items=int(settings.get('max_items', 8)),
        exploration=float(settings.get('exploration', '.22')), mode=mode, category=category,
        duration_filter=payload.duration_filter or settings.get('duration_filter', 'any'),
        exclude=payload.exclude, nonce=payload.nonce, taste=taste, profile=prof,
        order_by=payload.order_by, published_within=payload.published_within,
        selected_categories=payload.categories, moods=payload.moods, new_channels_only=payload.new_channels_only, query=payload.query, from_request=bool(payload.request_id))
    # Session JSON is a presentation snapshot, never the source of title truth.
    today = datetime.now().astimezone().date().isoformat()
    with connect() as conn:
        conn.execute('''INSERT INTO sessions(session_date,mood,created_at,target_minutes,items_json) VALUES(?,?,?,?,?)
            ON CONFLICT(session_date,mood) DO UPDATE SET items_json=excluded.items_json,created_at=excluded.created_at''',
            (today, f'{mode}:{category}', now_iso(), 0, json.dumps(items, ensure_ascii=False)))
    # Resolve only film trailers actually needed in this view; never inject films into Videos.
    if mode in {'films', 'saved'}:
        with connect() as conn:
            for item in items:
                if item.get('is_film') and not item.get('trailer_url'):
                    title = item.get('film_title') or item['title']
                    old = conn.execute("SELECT id,status FROM jobs WHERE kind='trailer_search' AND json_extract(payload_json,'$.film_title')=? AND status IN ('pending','working','done','failed') ORDER BY id DESC LIMIT 1", (title,)).fetchone()
                    item['trailer_status'] = old['status'] if old else 'pending'
                    if not old:
                        insert_job(conn, 'trailer_search', {'film_title': title, 'request_id': uuid.uuid4().hex[:16]})
    return {'date': today, 'mode': mode, 'category': category, 'items': decorate(items), 'profile': brief_profile(prof), 'cached': False, 'exhausted': not bool(items), 'request_id': payload.request_id}


# Kept as a compatibility entry point for extensions/tests predating V8.
def discovery_queries(prof: dict[str, Any], mode: str, category: str) -> list[dict[str, str]]:
    intent = Intent(mode='films' if mode == 'films' else 'videos', categories=[] if category == 'all' else [category])
    return plan_queries(prof, intent, 0)


def insert_job(conn, kind: str, payload: dict[str, Any]) -> int:
    t = now_iso()
    return conn.execute("INSERT INTO jobs(kind,payload_json,status,created_at,updated_at) VALUES(?,?,'pending',?,?)", (kind, json.dumps(payload, ensure_ascii=False), t, t)).lastrowid

def queue_discovery(conn, mode: str, category: str, query: str = '', order_by: str = 'recommended', *, intent: Intent | None = None, persist: bool = True) -> dict[str, Any]:
    intent = intent or intent_from_payload({'mode': mode, 'category': category, 'query': query, 'order_by': order_by})
    signature = json.dumps(intent.model_dump(), ensure_ascii=False, sort_keys=True)
    active = conn.execute("SELECT payload_json FROM jobs WHERE kind='youtube_search' AND status IN ('pending','working')").fetchall()
    for row in active:
        p = json.loads(row[0])
        if p.get('intent_signature') == signature:
            rows = conn.execute("SELECT payload_json FROM jobs WHERE json_extract(payload_json,'$.request_id')=?", (p['request_id'],)).fetchall()
            return {'ok': True, 'request_id': p['request_id'], 'jobs': len(rows),
                    'queries': [{'query':json.loads(r[0]).get('query',''), 'category':json.loads(r[0]).get('search_category','')} for r in rows],
                    'intent': intent.model_dump(), 'reused': True}
    row = conn.execute("SELECT value FROM settings WHERE key='_discovery_round'").fetchone()
    turn = int(row[0]) if row else 0
    queries = plan_queries(data()[3], intent, turn)
    if not queries:
        return {'ok': True, 'request_id': '', 'jobs': 0, 'queries': [], 'intent': intent.model_dump()}
    conn.execute("INSERT INTO settings(key,value) VALUES('_discovery_round',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(turn+1),))
    if persist:
        conn.execute("INSERT INTO settings(key,value) VALUES('discovery_intent',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (json.dumps(intent.model_dump(), ensure_ascii=False),))
    rid = uuid.uuid4().hex[:16]
    common = {**intent.model_dump(), 'request_id':rid, 'category': category,
              'limit':24, 'requested_query':intent.query, 'intent_signature':signature,
              'collection_version':8, 'per_channel_limit':3, 'diverse_results':True}
    for q in queries:
        insert_job(conn, 'youtube_search', {**common, 'query':q['query'], 'result_kind':q['kind'],
                   'search_category':q.get('category',''), 'order_by':q['order_by']})
    return {'ok':True, 'request_id':rid, 'jobs':len(queries), 'queries':queries, 'intent':intent.model_dump(), 'reused':False}


@app.post('/api/discovery/request')
async def discovery_request(payload: DiscoveryPayload):
    mode, category = resolve_selection(payload)
    if mode == 'saved':
        return {'ok': True, 'request_id': '', 'jobs': 0, 'queries': []}
    try:
        intent = intent_from_payload(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        result = queue_discovery(conn, mode, category, payload.query, payload.order_by, intent=intent, persist=payload.persist_intent)
    await notify_extension()
    return result


@app.get('/api/discovery/results/{request_id}')
def discovery_results(request_id: str):
    with connect() as conn:
        items = rows_to_dict(conn.execute('SELECT v.* FROM discovery_results d JOIN videos v ON v.url=d.video_url WHERE request_id=? ORDER BY v.id DESC', (request_id,)))
        row = conn.execute("SELECT payload_json FROM jobs WHERE json_extract(payload_json,'$.request_id')=? LIMIT 1", (request_id,)).fetchone()
    context = json.loads(row[0]) if row else {}
    _, _, _, prof, taste = data()
    valid = []
    for v in items:
        info = enriched_info(v, prof)
        if clean_title(v['title']) and matches_categories(info, context.get('mode','videos'), context.get('categories',[]), context.get('category','all')) and not excluded_by_taste(v,taste,info):
            valid.append(v)
    return {'items': decorate(valid[:100]), 'total': len(valid)}


class ScheduleRun(BaseModel):
    occurrence: str = Field(max_length=60)
    local_slot: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')


@app.post('/api/schedule/run')
async def run_schedule(payload: ScheduleRun):
    settings = get_settings()
    if settings.get('auto_discovery') != '1' or payload.local_slot not in json.loads(settings.get('search_times', '[]')):
        return {'ok': True, 'skipped': True}
    try:
        when = datetime.fromisoformat(payload.occurrence.replace('Z', '+00:00'))
        if not when.tzinfo:
            raise ValueError()
        seconds = (datetime.now(timezone.utc) - when).total_seconds()
    except ValueError:
        raise HTTPException(400, 'Horaire invalide.')
    max_delay = 4 * 3600 if settings.get('schedule_catch_up', '1') == '1' else 5 * 60
    if seconds < -60 or seconds > max_delay:
        return {'ok': True, 'skipped': True}
    occurrence = when.astimezone(timezone.utc).isoformat()
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT request_id FROM schedule_runs WHERE occurrence=?', (occurrence,)).fetchone()
        if row:
            result = {'ok': True, 'request_id': row['request_id'], 'reused': True}
        else:
            try:
                intent = validate_intent(Intent.model_validate(json.loads(settings.get('discovery_intent','{}'))))
            except (ValueError, TypeError):
                intent = Intent()
            result = queue_discovery(conn, intent.mode, 'all', intent=intent, persist=False)
            conn.execute('INSERT INTO schedule_runs(occurrence,local_slot,request_id,created_at) VALUES(?,?,?,?)',
                         (occurrence,payload.local_slot,result['request_id'],now_iso()))
    await notify_extension()
    return result


@app.get('/api/schedule/status')
def schedule_status():
    with connect() as conn:
        rows = [dict(r) for r in conn.execute('SELECT * FROM schedule_runs ORDER BY occurrence DESC LIMIT 10')]
    return {'runs': [{**r, **discovery_status(r['request_id'])} for r in rows]}


@app.get('/api/discovery/latest')
def latest_discovery():
    with connect() as conn:
        row = conn.execute("SELECT payload_json,created_at FROM jobs WHERE kind='youtube_search' AND status IN ('pending','working','done') ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return {'request_id': '', 'finished': False}
    payload = json.loads(row['payload_json'])
    rid = payload.get('request_id', '')
    result = discovery_status(rid)
    # Stored signature is the complete original intent (not a per-query sort).
    try:
        result['intent'] = Intent.model_validate(json.loads(payload.get('intent_signature','{}'))).model_dump()
    except ValueError:
        pass
    return {**result, 'created_at': row['created_at']}


@app.get('/api/discovery/status/{request_id}')
def discovery_status(request_id: str):
    with connect() as conn:
        rows = conn.execute("SELECT status,payload_json FROM jobs WHERE json_extract(payload_json,'$.request_id')=?", (request_id,)).fetchall()
        retained = conn.execute('SELECT COUNT(*) FROM discovery_results WHERE request_id=?',(request_id,)).fetchone()[0]
        channels = conn.execute("SELECT COUNT(DISTINCT lower(v.channel)) FROM discovery_results d JOIN videos v ON v.url=d.video_url WHERE request_id=? AND v.channel<>''",(request_id,)).fetchone()[0]
    payloads = [json.loads(r['payload_json']) for r in rows]
    states = [r['status'] for r in rows]
    errors = [p.get('error','') for r,p in zip(rows,payloads) if r['status']=='failed']
    pending = sum(s in {'pending','working'} for s in states)
    return {'request_id': request_id, 'total':len(states), 'done':states.count('done'), 'pending':pending,
            'failed':states.count('failed'), 'cancelled':states.count('cancelled'),
            'imported':sum(int(p.get('imported',0)) for p in payloads),
            'new':sum(int(p.get('new',0)) for p in payloads), 'scanned':sum(int(p.get('scanned',0)) for p in payloads),
            'filtered':sum(int(p.get('filtered',0)) for p in payloads), 'retained':retained, 'channels':channels,
            'queries':[{'query':p.get('query',''), 'status':r['status'], 'category':p.get('search_category',''), 'new':p.get('new',0)} for r,p in zip(rows,payloads) if p.get('query')],
            'intent': {k:payloads[0].get(k) for k in Intent.model_fields if k != 'query'} | {'query':payloads[0].get('requested_query','')} if payloads else None,
            'errors':[e for e in errors if e], 'finished':bool(states) and pending==0}

@app.post('/api/jobs/cancel')
def cancel_jobs(payload: CancelPayload):
    with connect() as conn:
        result = conn.execute("UPDATE jobs SET status='cancelled',updated_at=? WHERE status IN ('pending','working') AND json_extract(payload_json,'$.request_id')=?", (now_iso(), payload.request_id))
    return {'ok': True, 'cancelled': result.rowcount}

@app.post('/api/repair/request')
async def repair_request(payload: RepairPayload):
    rid = uuid.uuid4().hex[:16]
    with connect() as conn:
        row = conn.execute("SELECT payload_json FROM jobs WHERE kind='metadata_repair' AND status IN ('pending','working') LIMIT 1").fetchone()
        if row:
            return {'ok': True, 'request_id': json.loads(row[0])['request_id'], 'reused': True}
        condition = '' if payload.retry else "AND COALESCE(json_extract(metadata_json,'$.metadata_unavailable'),0)<>1"
        if payload.scope == 'dates':
            rows = conn.execute("SELECT DISTINCT youtube_id FROM videos WHERE source='candidate' AND title<>'' AND youtube_id<>'' AND COALESCE(json_extract(metadata_json,'$.published_at'),'')='' ORDER BY last_seen DESC LIMIT ?", (min(payload.limit,500),)).fetchall()
        else:
            rows = conn.execute(f"SELECT DISTINCT youtube_id FROM videos WHERE title='' AND youtube_id<>'' {condition} ORDER BY CASE WHEN source='candidate' THEN 0 ELSE 1 END,last_seen DESC LIMIT ?", (payload.limit,)).fetchall()
        ids = [r[0] for r in rows]
        for offset in range(0, len(ids), 12):
            insert_job(conn, 'metadata_repair', {'request_id': rid, 'ids': ids[offset:offset+12], 'scope': payload.scope})
    if ids:
        await notify_extension()
    return {'ok': True, 'request_id': rid if ids else '', 'videos': len(ids), 'jobs': (len(ids)+11)//12}

class MetadataRequest(BaseModel):
    urls: list[str] = Field(max_length=12)


@app.post('/api/metadata/request')
async def request_metadata(payload: MetadataRequest):
    ids = []
    with connect() as conn:
        for raw in payload.urls:
            url = canonical_url(raw)
            row = conn.execute('SELECT * FROM videos WHERE url=?', (url,)).fetchone() if url else None
            if not row: continue
            item = rows_to_dict([row])[0]
            if item['youtube_id'] and not publication(item)['date']:
                ids.append(item['youtube_id'])
        ids = list(dict.fromkeys(ids))
        queued = set()
        for row in conn.execute("SELECT payload_json FROM jobs WHERE kind='metadata_repair' AND status IN ('pending','working')"):
            queued.update(json.loads(row[0]).get('ids',[]))
        ids = [v for v in ids if v not in queued]
        if ids:
            insert_job(conn, 'metadata_repair', {'request_id':uuid.uuid4().hex[:16], 'ids':ids, 'scope':'dates'})
    if ids: await notify_extension()
    return {'ok': True, 'queued': len(ids)}


@app.get('/api/metadata/video')
def metadata_video(url: str):
    url = canonical_url(url)
    with connect() as conn:
        row = conn.execute('SELECT * FROM videos WHERE url=?',(url,)).fetchone() if url else None
    return {'item': decorate(rows_to_dict([row]))[0] if row else None}


@app.get('/api/jobs/next')
def next_job(client_version: str = ''):
    if not client_version.startswith('0.8.'):
        return {'job': None, 'upgrade_required': True}
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        stale = conn.execute("SELECT id,payload_json FROM jobs WHERE status='working' AND updated_at<?", (cutoff,)).fetchall()
        for r in stale:
            p = json.loads(r['payload_json'])
            attempts = int(p.get('attempts', 0))
            p.update(attempts=attempts+1, error='Recherche interrompue. Relance Chrome ou réessaie.')
            conn.execute('UPDATE jobs SET status=?,payload_json=?,updated_at=? WHERE id=?', ('pending' if attempts < 1 else 'failed', json.dumps(p), now_iso(), r['id']))
        row = conn.execute("SELECT * FROM jobs WHERE status='pending' ORDER BY CASE WHEN kind='metadata_repair' THEN 1 ELSE 0 END,id LIMIT 1").fetchone()
        if not row:
            return {'job': None}
        conn.execute("UPDATE jobs SET status='working',updated_at=? WHERE id=?", (now_iso(), row['id']))
        return {'job': {'id': row['id'], 'kind': row['kind'], 'payload': json.loads(row['payload_json'])}}

@app.get('/api/jobs/{job_id}')
def job_state(job_id: int):
    with connect() as conn:
        row = conn.execute('SELECT status FROM jobs WHERE id=?', (job_id,)).fetchone()
    return {'status': row[0] if row else 'missing'}


def job_active(job_id: int) -> bool:
    with connect() as conn:
        row = conn.execute('SELECT status FROM jobs WHERE id=?', (job_id,)).fetchone()
    return bool(row and row[0] == 'working')


def finish_job(job_id: int, status: str = 'done', **details):
    with connect() as conn:
        row = conn.execute('SELECT payload_json,status FROM jobs WHERE id=?', (job_id,)).fetchone()
        if row and row['status'] != 'cancelled':
            p = json.loads(row['payload_json'])
            p.update(details)
            conn.execute('UPDATE jobs SET status=?,payload_json=?,updated_at=? WHERE id=?', (status, json.dumps(p, ensure_ascii=False), now_iso(), job_id))

@app.post('/api/jobs/fail')
def fail_job(payload: JobFail):
    finish_job(payload.job_id, 'failed', error=payload.error[:400])
    return {'ok': True}

@app.post('/api/jobs/search-result')
def search_result(payload: SearchResultPayload):
    from collections import Counter
    hist, cands, fbs, prof, taste = data()
    states, known = prof['states'], known_channels(prof)
    seen_urls = {v['url'] for v in hist}
    n = fresh = filtered = 0
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM jobs WHERE id=?',(payload.job_id,)).fetchone()
        if not row or row['status'] != 'working':
            return {'ok':True, 'ignored':True}
        context = json.loads(row['payload_json'])
        rid = context.get('request_id','')
        if payload.request_id and payload.request_id != rid:
            raise HTTPException(400, 'La réponse appartient à une autre recherche.')
        if row['kind'] not in {'youtube_search','home_scan'}:
            raise HTTPException(400, 'Type de recherche invalide.')
        counts = Counter()
        if rid:
            for v in conn.execute('SELECT v.channel FROM discovery_results d JOIN videos v ON v.url=d.video_url WHERE request_id=?',(rid,)):
                counts[channel_key(v[0])] += 1
        batch_urls = set()
        for raw in payload.items:
            v = normalize_item(raw)
            if not v or not clean_title(v.get('title')) or v['url'] in batch_urls:
                filtered += 1; continue
            batch_urls.add(v['url'])
            info, st, ch = enriched_info(v, prof), states.get(v['url'],{}), channel_key(v.get('channel',''))
            existing = conn.execute('SELECT source FROM videos WHERE url=?',(v['url'],)).fetchone()
            # History, dislikes and explicit exclusions NEVER become discoveries.
            if (v['url'] in seen_urls or (existing and existing['source']=='history') or st.get('seen') or st.get('rating')=='dislike'
                or excluded_by_taste(v,taste,info) or v.get('metadata',{}).get('unavailable')
                or not matches(info,context.get('mode','videos'),'all')
                or (context.get('new_channels_only') and (not ch or ch in known))):
                filtered += 1; continue
            already = conn.execute('SELECT 1 FROM discovery_results WHERE request_id=? AND video_url=?',(rid,v['url'])).fetchone()
            if ch and counts[ch] >= 4 and not already:
                filtered += 1; continue
            # Provenance is not a category assertion; actual metadata determines topics.
            v['metadata'] = {**v.get('metadata',{}), 'discovery_query':context.get('query',''),
                             'discovery_request_id':rid, 'discovery_category_hint':context.get('search_category',''),
                             'discovery_collected_at':now_iso()}
            if _upsert(conn,v,'candidate',now_iso()):
                if not existing: fresh += 1
                if not already:
                    conn.execute('INSERT OR IGNORE INTO discovery_results(request_id,video_url) VALUES(?,?)',(rid,v['url']))
                    counts[ch] += 1; n += 1
        context.update(imported=n, new=fresh, filtered=filtered, scanned=len(payload.items))
        conn.execute("UPDATE jobs SET status='done',payload_json=?,updated_at=? WHERE id=?",(json.dumps(context,ensure_ascii=False),now_iso(),payload.job_id))
        if batch_urls: touch(conn)
    return {'ok':True, 'imported':n, 'new':fresh, 'filtered':filtered}

@app.post('/api/jobs/metadata-result')
def metadata_result(payload: RepairResultPayload):
    if not job_active(payload.job_id):
        return {'ok': True, 'ignored': True}
    valid = [v for v in payload.items if clean_title(v.get('title'))]
    n = upsert_videos(valid, 'candidate', now_iso(), metadata_only=True)
    with connect() as conn:
        for vid in payload.failed_ids:
            conn.execute("UPDATE videos SET metadata_json=json_set(metadata_json,'$.metadata_unavailable',1) WHERE youtube_id=? AND title=''", (vid,))
        if payload.failed_ids:
            touch(conn)
    finish_job(payload.job_id, imported=n, unavailable=len(payload.failed_ids))
    return {'ok': True, 'repaired': n}

@app.post('/api/videos/correct')
def correct_video(payload: CorrectionPayload):
    with connect() as conn:
        row = conn.execute('SELECT * FROM videos WHERE url=?', (canonical_url(payload.url),)).fetchone()
    if not row:
        raise HTTPException(404, 'Vidéo introuvable.')
    item = rows_to_dict([row])[0]
    item['metadata'].update(manual_categories=[c for c in payload.categories if c in LABELS], manual_type=payload.content_type, manual_format=payload.format)
    upsert_videos([item], item['source'], now_iso(), metadata_only=True)
    return {'ok': True}

@app.post('/api/films')
async def add_film(payload: FilmPayload):
    title = payload.title.strip()
    if not title:
        raise HTTPException(400, 'Titre requis.')
    item = {'url': f'film://{quote_plus(title.lower())}', 'title': title, 'is_film': True, 'film_title': title,
            'metadata': {'manual_film': True, 'year': payload.year, 'note': payload.note}}
    upsert_video(item, 'candidate', now_iso())
    with connect() as conn:
        insert_job(conn, 'trailer_search', {'film_title': title, 'request_id': uuid.uuid4().hex[:16]})
    await notify_extension()
    return {'ok': True, 'url': item['url']}

@app.post('/api/jobs/trailer-result')
def trailer_result(payload: TrailerResult):
    url = canonical_url(payload.trailer_url)
    if not url or not url.startswith('https:'):
        raise HTTPException(400, 'Bande-annonce invalide.')
    if not job_active(payload.job_id):
        return {'ok': True, 'ignored': True}
    with connect() as conn:
        rows = conn.execute("SELECT id,metadata_json FROM videos WHERE film_title=? AND is_film=1", (payload.film_title,)).fetchall()
        date_fields = {k: v for k, v in payload.metadata.items() if k in {'published_at','published_label','published_source','published_observed_at','is_upcoming'}}
        for row in rows:
            meta = merge_publication(json.loads(row['metadata_json']), date_fields)
            meta['trailer_duration_seconds'] = payload.duration_seconds
            conn.execute('UPDATE videos SET trailer_url=?,thumbnail=?,metadata_json=? WHERE id=?', (url, payload.thumbnail, json.dumps(meta, ensure_ascii=False), row['id']))
        touch(conn)
    finish_job(payload.job_id)
    return {'ok': True}

@app.get('/api/settings')
def settings_get():
    return public_settings(get_settings())

@app.post('/api/settings')
async def settings_set(values: dict[str, Any]):
    safe: dict[str, Any] = {}
    bounds = {'evening_hour': (0, 23), 'evening_minute': (0, 59), 'max_items': (4, 12), 'target_minutes': (15, 300)}
    try:
        for key, (low, high) in bounds.items():
            if key in values:
                safe[key] = min(high, max(low, int(values[key])))
        if 'exploration' in values:
            safe['exploration'] = min(.6, max(0, float(values['exploration'])))
        # Compatibility field is permanently false: old tabs cannot re-enable playback.
        safe['preview_enabled'] = '0'
        for key in ('auto_discovery', 'schedule_catch_up'):
            if key in values:
                safe[key] = '1' if str(values[key]).lower() in {'1', 'true'} else '0'
        if 'search_times' in values:
            raw = values['search_times']
            if not isinstance(raw, list) or len(raw) > 8 or any(not isinstance(x,str) or not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', x) for x in raw):
                raise ValueError('Horaires invalides')
            slots = sorted(set(raw))
            enabled = safe.get('auto_discovery', get_settings().get('auto_discovery')) == '1'
            if enabled and not slots:
                raise ValueError('Ajoute au moins un horaire')
            safe['search_times'] = json.dumps(slots)
            if slots:
                safe['evening_hour'], safe['evening_minute'] = map(int, slots[0].split(':'))
        elif 'evening_hour' in safe or 'evening_minute' in safe:
            existing = get_settings()
            safe['search_times'] = json.dumps([f"{int(safe.get('evening_hour', existing.get('evening_hour',20))):02}:{int(safe.get('evening_minute',existing.get('evening_minute',30))):02}"])
        if values.get('duration_filter') in {'any', 'short', 'medium', 'long'}:
            safe['duration_filter'] = values['duration_filter']
        if 'discovery_intent' in values:
            intent = validate_intent(Intent.model_validate(values['discovery_intent']))
            safe['discovery_intent'] = json.dumps(intent.model_dump(), ensure_ascii=False)
        if 'accessibility' in values:
            a = values['accessibility']
            if not isinstance(a, dict): raise ValueError('Accessibilité invalide')
            if a.get('text_size','normal') not in {'normal','large','extra'} or a.get('motion','system') not in {'system','reduce'}:
                raise ValueError('Accessibilité invalide')
            safe['accessibility'] = json.dumps({
                'text_size':a.get('text_size','normal'), 'motion':a.get('motion','system'),
                **{k:str(a.get(k,default)).lower() in {'true','1'} for k,default in
                   [('high_contrast',False),('captions',False),('hover_selection',True),('keyboard_shortcuts',True),('edge_peek',True),('pip_return',True)]}})
        if 'taste' in values:
            if not isinstance(values['taste'], dict):
                raise ValueError('Goûts invalides')
            taste = {}
            for key in ('liked_categories', 'blocked_categories', 'liked_channels', 'blocked_channels', 'blocked_topics'):
                raw = values['taste'].get(key, [])
                if not isinstance(raw, list):
                    raise ValueError('Liste attendue')
                taste[key] = list(dict.fromkeys(str(v).strip()[:120] for v in raw[:80] if str(v).strip()))
            taste['avoid_long_interviews'] = str(values['taste'].get('avoid_long_interviews', False)).lower() in {'1', 'true'}
            taste['avoid_conspiracy'] = str(values['taste'].get('avoid_conspiracy', False)).lower() in {'1', 'true'}
            taste['liked_categories'] = [c for c in taste['liked_categories'] if c in LABELS]
            taste['blocked_categories'] = [c for c in taste['blocked_categories'] if c in LABELS]
            safe['taste'] = json.dumps(taste, ensure_ascii=False)
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400, 'Réglage invalide.')
    set_settings(safe)
    await notify_extension('settings_changed')
    return public_settings(get_settings())

app.include_router(library_router)

app.mount('/assets', StaticFiles(directory=WEB / 'assets'), name='assets')

@app.get('/manifest.webmanifest')
def manifest():
    return FileResponse(WEB / 'manifest.webmanifest', media_type='application/manifest+json', headers={'Cache-Control': 'no-cache'})

@app.get('/sw.js')
def sw():
    return FileResponse(WEB / 'sw.js', media_type='application/javascript', headers={'Cache-Control': 'no-cache'})

@app.get('/icons/{name}')
def icon(name: str):
    p = (WEB / 'icons' / name).resolve()
    if p.parent != (WEB / 'icons').resolve() or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)

@app.get('/{path:path}')
def spa(path: str):
    if path.startswith('api/'):
        raise HTTPException(404)
    return FileResponse(WEB / 'index.html', headers={'Cache-Control': 'no-cache'})
