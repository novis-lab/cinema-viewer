"""Explicit user preferences take priority over passive browsing history.

The conspiracy switch is a conservative lexical filter, not a truth classifier.
It does not label channels as conspiratorial or infer political opinions.
"""
from __future__ import annotations

import re
from typing import Any

from .metadata import classify, norm

FAVORITE_CHANNELS = ('Ego', 'Amixem', 'Astre')
HIDDEN_CHANNELS = ('LEGEND',)


def channel_key(value: str) -> str:
    return norm(value).lstrip('@').strip()


def phrase_match(text: str, phrases: list[str] | tuple[str, ...]) -> bool:
    text = norm(text)
    return any(re.search(r'(?<!\w)' + re.escape(norm(p)) + r'(?!\w)', text)
               for p in phrases if norm(p))


def apply_personal_defaults(existing: Any) -> dict[str, Any]:
    taste = dict(existing) if isinstance(existing, dict) else {}
    for key in ('liked_channels', 'blocked_channels'):
        raw = taste.get(key)
        taste[key] = [str(x).strip() for x in raw if str(x).strip()] if isinstance(raw, list) else []
    def merge(old: list[str], new: tuple[str, ...]) -> list[str]:
        result, seen = [], set()
        for name in old + list(new):
            if channel_key(name) not in seen:
                seen.add(channel_key(name))
                result.append(name)
        return result
    # The new, explicit request supersedes any contrary passive/older setting.
    favorites, hidden = set(map(channel_key, FAVORITE_CHANNELS)), set(map(channel_key, HIDDEN_CHANNELS))
    taste['liked_channels'] = merge([x for x in taste['liked_channels'] if channel_key(x) not in hidden], FAVORITE_CHANNELS)
    taste['blocked_channels'] = merge([x for x in taste['blocked_channels'] if channel_key(x) not in favorites], HIDDEN_CHANNELS)
    taste['avoid_conspiracy'] = True
    return taste


CONSPIRACY_SIGNALS = (
    'complotisme', 'complotiste', 'complotistes', 'theorie du complot', 'theories du complot',
    'terre plate', 'terre est plate', 'flat earth', 'chemtrails',
    'reptiliens gouvernent', 'reptiliens nous gouvernent',
)
CRITICAL_CONTEXT = (
    'debunk', 'debunking', 'debunker', 'debunkage', 'fact checking', 'fact-checking',
    'fact check', 'verification des faits', 'esprit critique', 'analyse critique',
    'demystifier', 'demystification', 'refuter', 'refutation', 'fausse theorie',
    'comprendre le complotisme', 'combattre le complotisme', 'contre le complotisme',
    'pourquoi c est faux', 'pourquoi c’est faux', "pourquoi c'est faux",
    'mythe de la terre plate', 'la terre plate est un mythe',
)


def excluded_by_taste(item: dict[str, Any], taste: dict[str, Any], info: dict[str, Any] | None = None) -> bool:
    """Use only provided metadata. This is intentionally editable in Mes goûts."""
    if channel_key(item.get('channel', '')) in {channel_key(x) for x in taste.get('blocked_channels', [])}:
        return True
    info = info or classify(item)
    if set(info.get('categories', [])) & set(taste.get('blocked_categories', [])):
        return True
    meta = item.get('metadata') or {}
    title = str(item.get('title') or '')
    keywords = meta.get('keywords') or []
    if not isinstance(keywords, list):
        keywords = []
    keywords_text = ' '.join(str(x) for x in keywords[:60])
    description = str(meta.get('description') or '')[:2500]
    if phrase_match(f'{title} {keywords_text} {description}', taste.get('blocked_topics', [])):
        return True
    if taste.get('avoid_long_interviews') and info.get('content_type') == 'video':
        try:
            duration = float(item.get('duration_seconds') or 0)
        except (TypeError, ValueError):
            duration = 0
        if duration >= 1200 and phrase_match(title, ('interview', 'entretien', 'podcast', 'témoignage', 'temoignage')):
            return True
    if taste.get('avoid_conspiracy') and info.get('content_type') == 'video':
        # Never silently remove an entire genre (science, mysteries, interviews),
        # nor equate all videos about a conspiracy with promoting that conspiracy.
        signal = phrase_match(f'{title} {keywords_text}', CONSPIRACY_SIGNALS)
        critical = phrase_match(title, CRITICAL_CONTEXT)
        if signal and not critical:
            return True
    return False
