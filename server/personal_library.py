"""Durable UI state, real playback checkpoints and a searchable personal library.

An imported YouTube history proves neither a precise timestamp nor a playback
position. It is kept visible but never used to invent a resume checkpoint.
"""
from __future__ import annotations

import json
import math
import re
import time
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .db import _upsert, connect, get_settings, now_iso, rows_to_dict, touch
from .metadata import LABELS, canonical_url, clean_title, norm
from .preferences import excluded_by_taste
from .publication import publication
from .recommender import FILM_FILTERS, VIDEO_FILTERS, feedback_state, item_info

router = APIRouter()


def timestamp(value: int) -> int:
    return min(value, int(time.time() * 1000) + 60_000)


def get_progress_map() -> dict[str, dict[str, Any]]:
    with connect() as conn:
        rows = [dict(r) for r in conn.execute('SELECT * FROM playback ORDER BY client_at')]
    # Also index a manual film under its film:// URL, without declaring it watched.
    out = {}
    for row in rows:
        row['completed'] = bool(row['completed'])
        out[row['video_url']] = row
        out[row['item_url']] = row
    return out


def decorate(items: list[dict[str, Any]], *, progress=None) -> list[dict[str, Any]]:
    progress = progress if progress is not None else get_progress_map()
    with connect() as conn:
        states = feedback_state([dict(r) for r in conn.execute('SELECT * FROM feedback ORDER BY id')])
    out = []
    for v in items:
        info = v.get("classification") or item_info(v)
        item = dict(v)
        state = states.get(v['url'], {})
        item.update(classification=info, categories=info['categories'],
                    category_labels=[LABELS[c] for c in info['categories'] if c in LABELS],
                    is_film=int(info['content_type'] in {'film', 'series'}),
                    saved=bool(state.get('saved')), rating=state.get('rating', ''), seen=bool(state.get('seen')),
                    progress=progress.get(v['url']))
        item['date_is_approximate'] = not bool(v.get('watched_at'))
        item['publication'] = publication(v)
        if not item.get('reason'):
            item['reason'] = 'Dans ta bibliothèque personnelle.'
        out.append(item)
    return out


def library_rows() -> list[dict[str, Any]]:
    with connect() as conn:
        return rows_to_dict(conn.execute('SELECT * FROM videos ORDER BY last_seen DESC,id DESC'))


def text_score(item: dict[str, Any], query: str) -> float:
    query = norm(query).strip()
    if not query:
        return 1
    words = re.findall(r'[\w]+', query)
    title, channel = norm(item.get('title', '')), norm(item.get('channel', ''))
    meta = item.get('metadata') or {}
    keywords = meta.get('keywords') or []
    if not isinstance(keywords, list):
        keywords = []
    description = norm(str(meta.get('description', ''))[:8000] + ' ' + ' '.join(map(str, keywords[:80])))
    combined = ' '.join([title, channel, description, str(item.get('youtube_id', ''))])
    if not words or not all(w in combined for w in words):
        return 0
    return (10 if query in title else 0) + sum(5 if w in title else 3 if w in channel else 1 for w in words)


@router.get('/api/history')
def history(q: str = '', status: Literal['all', 'in_progress', 'completed', 'imported'] = 'all', offset: int = 0, limit: int = 30):
    if len(q) > 200:
        raise HTTPException(400, 'Recherche trop longue.')
    progress = get_progress_map()
    with connect() as conn:
        seen_states = feedback_state([dict(r) for r in conn.execute('SELECT * FROM feedback ORDER BY id')])
    items = []
    progress_urls = {p['video_url'] for p in progress.values()}
    for v in library_rows():
        # A film whose trailer was watched is not itself a watched film.
        if v['source'] != 'history' and v['url'] not in progress_urls and not seen_states.get(v['url'],{}).get('seen'):
            continue
        p = progress.get(v['url'])
        in_progress = p and not p['completed'] and p['position_seconds'] > 0
        imported = bool(v.get('metadata', {}).get('imported_from_history')) and not v.get('watched_at')
        if status == 'in_progress' and not in_progress:
            continue
        if status == 'completed' and not (p and p['completed']):
            continue
        if status == 'imported' and not imported:
            continue
        if not text_score(v, q):
            continue
        items.append(v)
    def order(v):
        p = progress.get(v['url'])
        actual = p['updated_at'] if p else v.get('watched_at')
        rank = v.get('metadata', {}).get('history_rank', 999999)
        try: rank = float(rank)
        except (TypeError, ValueError): rank = 999999
        return (bool(actual), str(actual or ''), -rank, v.get('id', 0))
    items.sort(key=order, reverse=True)
    offset, limit = max(0, offset), min(100, max(1, limit))
    return {'items': decorate(items[offset:offset + limit], progress=progress), 'total': len(items),
            'offset': offset, 'has_more': offset + limit < len(items)}


@router.get('/api/catalog/search')
def search(q: str = '', mode: Literal['all', 'videos', 'films'] = 'all', offset: int = 0, limit: int = 30):
    q = q.strip()
    if len(q) > 200:
        raise HTTPException(400, 'Recherche trop longue.')
    if not q:
        return {'items': [], 'total': 0, 'offset': 0, 'has_more': False}
    scored = []
    taste = json.loads(get_settings().get('taste', '{}'))
    for item in library_rows():
        if not clean_title(item.get('title')):
            continue
        info = item_info(item)
        film = info['content_type'] in {'film', 'series'}
        if (mode == 'videos' and film) or (mode == 'films' and not film):
            continue
        # Keep recommendations and direct discovery consistent with explicit dislikes.
        # The unfiltered imported record is still available in Historique.
        if excluded_by_taste(item, taste, info):
            continue
        score = text_score(item, q)
        if score:
            scored.append((score, item))
    scored.sort(key=lambda x: (x[0], x[1].get('last_seen', '')), reverse=True)
    offset, limit = max(0, offset), min(100, max(1, limit))
    return {'items': decorate([v for _, v in scored[offset:offset + limit]]), 'total': len(scored),
            'offset': offset, 'has_more': offset + limit < len(scored)}


class Checkpoint(BaseModel):
    item: dict[str, Any]
    position_seconds: float = Field(ge=0, le=86400, allow_inf_nan=False)
    duration_seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)
    played_seconds: float = Field(default=0, ge=0, le=86400, allow_inf_nan=False)
    ended: bool = False
    preview: bool = False
    origin: Literal['cinema', 'youtube'] = 'cinema'
    client_at: int = Field(ge=1)


@router.post('/api/playback')
def checkpoint(payload: Checkpoint):
    if payload.preview or payload.played_seconds < .1:
        return {'ok': True, 'recorded': False}
    raw = dict(payload.item)
    item_url = canonical_url(raw.get('url', ''))
    if not item_url:
        raise HTTPException(400, 'Vidéo invalide.')
    is_film = bool(raw.get('is_film'))
    video_url = canonical_url(raw.get('trailer_url', '')) if is_film else item_url
    if not video_url or not video_url.startswith('https://www.youtube.com/watch?v='):
        raise HTTPException(400, 'Lien YouTube invalide.')
    if is_film:
        raw = {**raw, 'url': video_url, 'title': f"{raw.get('film_title') or raw.get('title', '')} — Bande-annonce",
               'is_film': True, 'trailer_url': video_url,
               'metadata': {'tracked_real_playback': True, 'trailer_only': True}}
    else:
        raw['metadata'] = {**(raw.get('metadata') or {}), 'tracked_real_playback': True}
    raw['metadata']['playback_origin'] = payload.origin
    raw.update(watched_seconds=payload.played_seconds, total_seconds=payload.duration_seconds,
               watched_at=now_iso(), duration_seconds=round(payload.duration_seconds) or raw.get('duration_seconds'))
    position = min(payload.position_seconds, payload.duration_seconds) if payload.duration_seconds else payload.position_seconds
    completed = bool(payload.ended and payload.duration_seconds > 0)
    at = timestamp(payload.client_at)
    with connect() as conn:
        conn.execute('BEGIN IMMEDIATE')
        old = conn.execute('SELECT client_at FROM playback WHERE video_url=?', (video_url,)).fetchone()
        if old and old['client_at'] > at:
            return {'ok': True, 'recorded': False, 'stale': True}
        if not _upsert(conn, raw, 'history', now_iso()):
            raise HTTPException(400, 'Métadonnées invalides.')
        conn.execute('''INSERT INTO playback(video_url,item_url,position_seconds,duration_seconds,completed,origin,client_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(video_url) DO UPDATE SET item_url=excluded.item_url,
            position_seconds=excluded.position_seconds,duration_seconds=excluded.duration_seconds,completed=excluded.completed,
            origin=excluded.origin,client_at=excluded.client_at,updated_at=excluded.updated_at''',
            (video_url, item_url, position, payload.duration_seconds, int(completed), payload.origin, at, now_iso()))
        touch(conn)
    return {'ok': True, 'recorded': True, 'position_seconds': position, 'completed': completed}


@router.get('/api/playback/recent')
def recent_playback():
    with connect() as conn:
        # Only the latest actual playback controls the resume banner. If it ended,
        # do not suddenly revive an older, unrelated unfinished video.
        p = conn.execute('SELECT * FROM playback ORDER BY client_at DESC LIMIT 1').fetchone()
        if not p or p['completed'] or p['position_seconds'] <= 0:
            return {'item': None, 'items': resume_items(conn)}
        row = conn.execute('SELECT * FROM videos WHERE url=?', (p['item_url'],)).fetchone()
        if not row:
            row = conn.execute('SELECT * FROM videos WHERE url=?', (p['video_url'],)).fetchone()
    return {'item': decorate(rows_to_dict([row]))[0] if row else None, 'items': resume_list()}


def resume_items(conn, limit=8):
    rows = conn.execute('''SELECT p.* FROM playback p LEFT JOIN resume_hidden h ON h.video_url=p.video_url
        WHERE p.completed=0 AND p.position_seconds>0 AND (h.hidden_at IS NULL OR p.client_at>h.hidden_at)
        ORDER BY p.client_at DESC LIMIT ?''', (limit,)).fetchall()
    result = []
    for p in rows:
        row = conn.execute('SELECT * FROM videos WHERE url=?', (p['item_url'],)).fetchone()
        row = row or conn.execute('SELECT * FROM videos WHERE url=?', (p['video_url'],)).fetchone()
        if row: result.extend(rows_to_dict([row]))
    return decorate(result)


def resume_list():
    with connect() as conn: return resume_items(conn)


class ResumeDismiss(BaseModel):
    url: str


@router.post('/api/playback/dismiss')
def dismiss_resume(payload: ResumeDismiss):
    url = canonical_url(payload.url)
    if not url: raise HTTPException(400, 'Vidéo invalide.')
    with connect() as conn:
        rows = conn.execute('SELECT video_url FROM playback WHERE video_url=? OR item_url=?', (url,url)).fetchall()
        for r in rows:
            conn.execute('INSERT OR REPLACE INTO resume_hidden(video_url,hidden_at) VALUES(?,?)', (r['video_url'], int(time.time()*1000)))
    return {'ok': True}


class ViewerState(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=6)
    moods: list[str] = Field(default_factory=list, max_length=3)
    query: str = Field(default='', max_length=200)
    new_channels_only: bool = False
    request_id: str = Field(default='', max_length=32, pattern=r'^[a-zA-Z0-9_-]*$')
    order_by: Literal['recommended', 'newest'] = 'recommended'
    published_within: Literal[0, 7, 30] = 0
    mode: Literal['videos', 'films', 'saved'] = 'videos'
    category: str = 'all'
    duration_filter: Literal['any', 'short', 'medium', 'long'] = 'any'
    urls: list[str] = Field(default_factory=list, max_length=1000)
    selected_url: str = ''
    trail: list[str] = Field(default_factory=list, max_length=1000)
    shuffle_round: int = Field(default=0, ge=0)
    client_at: int = Field(ge=1)


@router.post('/api/viewer-state')
def save_state(payload: ViewerState):
    filters = FILM_FILTERS if payload.mode == 'films' else VIDEO_FILTERS
    if payload.category not in filters and payload.mode != 'saved':
        raise HTTPException(400, 'Catégorie invalide.')
    if any(c not in filters or c == 'all' for c in payload.categories):
        raise HTTPException(400, 'Catégorie invalide.')
    obj = payload.model_dump()
    obj['urls'] = list(dict.fromkeys(u for v in payload.urls if (u := canonical_url(v))))
    obj['trail'] = list(dict.fromkeys(u for v in payload.trail if (u := canonical_url(v))))
    obj['selected_url'] = canonical_url(payload.selected_url) or ''
    obj['client_at'] = timestamp(payload.client_at)
    with connect() as conn:
        conn.execute('''INSERT INTO viewer_state(id,data_json,client_at) VALUES(1,?,?)
            ON CONFLICT(id) DO UPDATE SET data_json=excluded.data_json,client_at=excluded.client_at
            WHERE excluded.client_at>=viewer_state.client_at''', (json.dumps(obj), obj['client_at']))
    return {'ok': True}


@router.get('/api/viewer-state')
def restore_state():
    with connect() as conn:
        row = conn.execute('SELECT data_json FROM viewer_state WHERE id=1').fetchone()
        if not row:
            return {'state': None, 'items': []}
        obj = json.loads(row['data_json'])
        videos = {v['url']: v for v in rows_to_dict(conn.execute('SELECT * FROM videos'))}
    taste = json.loads(get_settings().get('taste', '{}'))
    items = [videos[url] for url in obj.get('urls', []) if url in videos and clean_title(videos[url].get('title')) and not excluded_by_taste(videos[url], taste)]
    # Preserve the exact display order, including the just-watched item; do not
    # run the unseen-only recommender when restoring a viewing session.
    return {'state': obj, 'items': decorate(items)}
