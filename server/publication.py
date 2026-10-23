"""Publication dates read from YouTube pages, never from our import timestamps.

An exact microformat date outranks a relative card label. Relative dates are
kept explicitly approximate; the estimate is used for sorting, not presented
as a made-up calendar date. This module does not make network requests.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

UTC = timezone.utc

def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?:T[\d:.,+Z-]+)?', value.strip()):
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
        return dt.replace(tzinfo=UTC) if not dt.tzinfo else dt.astimezone(UTC)
    except (TypeError, ValueError, OverflowError):
        return None


def _relative(value: str, observed: datetime) -> datetime | None:
    text = unicodedata.normalize('NFKD', value).encode('ascii', 'ignore').decode().lower().strip()
    # Only recognisable publication labels; no numeric counts, durations or titles.
    match = re.search(r'(?:il y a\s+)?(\d+)\s*(seconde?s?|seconds?|minute?s?|minutes?|heures?|hours?|jours?|days?|semaines?|weeks?|mois|months?|ans?|annees?|years?)\b', text)
    if not match or not ('il y a' in text or 'ago' in text):
        if text in {"aujourd'hui", 'today'}: return observed
        if text in {'hier', 'yesterday'}: return observed - timedelta(days=1)
        return None
    n, unit = int(match[1]), match[2]
    seconds = 1 if unit.startswith('second') else 60 if unit.startswith('min') else 3600 if unit.startswith(('heur','hour')) else 86400 if unit.startswith(('jour','day')) else 604800 if unit.startswith(('semai','week')) else 2592000 if unit in {'mois','month','months'} else 31536000
    if n > 50000 or n * seconds > 120 * 31536000: return None
    return observed - timedelta(seconds=n * seconds)


def publication(item: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    meta = item.get('metadata') or {}
    now = now or datetime.now(UTC)
    exact = parse_iso(meta.get('published_at'))
    label = str(meta.get('published_label') or '')[:180]
    observed = parse_iso(meta.get('published_observed_at'))
    upcoming = bool(meta.get('is_upcoming'))
    if exact:
        return {'date': str(meta['published_at']), 'label': '', 'precision': 'day' if len(str(meta['published_at'])) == 10 else 'second',
                'sort_at': exact.isoformat(), 'approximate': False, 'source': str(meta.get('published_source') or 'youtube_page'),
                'upcoming': upcoming or exact > now + timedelta(days=1)}
    estimate = _relative(label, observed) if label and observed else None
    if estimate:
        return {'date': None, 'label': label, 'precision': 'relative', 'sort_at': estimate.isoformat(),
                'observed_at': observed.isoformat(), 'approximate': True, 'source': 'youtube_card', 'upcoming': upcoming}
    return {'date': None, 'label': '', 'precision': 'unknown', 'sort_at': None, 'approximate': False, 'source': '', 'upcoming': upcoming}


def merge_publication(old: dict, incoming: dict) -> dict:
    """Do not erase an exact date when revisiting a card with fewer fields."""
    result = {**old, **incoming}
    keys = ('published_at', 'published_source', 'published_label', 'published_observed_at')
    for key in keys:
        if not incoming.get(key) and old.get(key): result[key] = old[key]
    if parse_iso(old.get('published_at')) and not parse_iso(incoming.get('published_at')):
        result['published_at'] = old['published_at']
        result['published_source'] = old.get('published_source', 'youtube_page')
    return result
