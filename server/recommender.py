"""Local recommender: hard filters first, feedback-aware ranking second.

Word-boundary taxonomy + supplied metadata + learned channel labels + TF-IDF taste
profile. Scores are internal ranking utilities, NOT probabilities.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from statistics import median
from typing import Any

from .metadata import VERSION as CLASSIFICATION_VERSION, LABELS, classify, clean_title, lexical_categories, norm
from .preferences import channel_key, excluded_by_taste
from .publication import publication, parse_iso

STOPWORDS = set('''de du des le la les un une et ou a au aux en dans sur pour par avec sans ce cette ces se son sa ses que qui quoi quand comment pourquoi est sont pas plus nous vous ils elle elles lui ici tous tout toute jamais vraiment video videos youtube officiel officielle official francais francaise french full nouveau nouvelle nouveaux nouvelles bande annonce trailer partie episode decouvrez incroyable regarder voir documentaire documentaires analyse histoire bien faire fait voici meilleur meilleurs complet complete tres comme mais mon ton notre votre ses mes tes the of and to in on for with from is are this that why how what you your we it its as an at by not all'''.split())

VIDEO_FILTERS = {
    'all': 'Pour moi', 'documentary': 'Documentaires', 'science': 'Science & tech',
    'mystery': 'Enquêtes & énigmes', 'gaming': 'Gaming', 'chill': 'Détente', 'entertainment': 'Divertissement',
    'history': 'Histoire', 'nature': 'Nature', 'travel': 'Voyage', 'cinema': 'Culture cinéma',
    'music': 'Musique', 'sport': 'Sport', 'auto': 'Auto & mécanique', 'business': 'Entrepreneuriat',
    'food': 'Cuisine', 'art': 'Art & création',
}
FILM_FILTERS = {'all': 'Tous', 'thriller': 'Thriller', 'horror': 'Horreur', 'scifi': 'Science-fiction', 'comedy': 'Comédie', 'animation': 'Animation'}


def categories(text: str) -> set[str]:
    return set(lexical_categories(text))


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r'[a-z0-9]{3,}', norm(text)) if w not in STOPWORDS and not w.isdigit()}


def dt(value: str | None) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return d.replace(tzinfo=timezone.utc) if not d.tzinfo else d
    except (ValueError, TypeError):
        return None


def feedback_state(feedback: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = defaultdict(dict)
    ordered = sorted(enumerate(feedback), key=lambda pair: (str(pair[1].get('created_at', '')), int(pair[1].get('id', pair[0]))))
    for _, f in ordered:
        state = states[f['video_url']]
        action = f['action']
        if action in {'love', 'like', 'meh', 'dislike', 'neutral'}:
            state['rating'] = action
        elif action in {'save', 'later', 'unsave'}:
            state['saved'] = action != 'unsave'
        elif action in {'seen', 'unseen'}:
            state['seen'] = action == 'seen'
        elif action == 'not_today':
            state['not_today'] = f.get('created_at')
    return dict(states)


def item_info(v: dict[str, Any]) -> dict[str, Any]:
    info = (v.get('metadata') or {}).get('classification')
    return info if isinstance(info, dict) and info.get('version') == CLASSIFICATION_VERSION else classify(v)


def build_profile(history: list[dict[str, Any]], feedback: list[dict[str, Any]], candidates: list[dict[str, Any]] | None = None, taste: dict[str, Any] | None = None) -> dict[str, Any]:
    taste = taste or {}
    now = datetime.now(timezone.utc)
    states = feedback_state(feedback)
    lookup = {v['url']: v for v in (candidates or []) + history}
    cat: Counter = Counter()
    channels: Counter = Counter()
    channel_names: dict[str, str] = {}
    word_profile: Counter = Counter()
    document_frequency: Counter = Counter()
    durations = []
    channel_examples: dict[str, Counter] = defaultdict(Counter)
    channel_counts: Counter = Counter()
    quality_count = 0
    weights = []
    for v in history:
        if excluded_by_taste(v, taste):
            continue
        title = clean_title(v.get('title'))
        ch = channel_key(v.get('channel', ''))
        if not title:
            # Do not train a classifier on "50:31 En cours de lecture".
            continue
        quality_count += 1
        meta = v.get('metadata') or {}
        if meta.get('history_rank') is not None and meta.get('approximate_date'):
            rank = max(0, float(meta.get('history_rank') or 0))
            decay = .55 + .45 * math.exp(-rank / max(150, len(history) * .55))
        else:
            age = max(0, (now - (dt(v.get('watched_at') or v.get('last_seen')) or now)).days)
            decay = .5 + .5 * math.exp(-age / 35)
        # Unknown completion is neutral, not a fabricated full viewing.
        completion_weight = 1.0
        if v.get('watched_at') and float(v.get('total_seconds') or 0) > 0:
            completion = min(1.0, float(v.get('watched_seconds') or 0) / float(v['total_seconds']))
            completion_weight = .35 + .9 * completion
        w = decay * completion_weight
        explicit = states.get(v['url'], {}).get('rating')
        if explicit == 'dislike':
            w = 0
        elif explicit == 'meh':
            w *= .25
        info = item_info(v)
        for c in info['categories']:
            cat[c] += w
            if ch:
                channel_examples[ch][c] += 1
        if ch:
            channel_counts[ch] += 1
            channels[ch] += w
            channel_names[ch] = v.get('channel', ch)
        ts = tokens(title)
        document_frequency.update(ts)
        weights.append((ts, w))
        dur = int(v.get('duration_seconds') or 0)
        if 60 <= dur <= 14400:
            durations.append(dur)
    idf = {t: 1 + math.log((quality_count + 1) / (freq + 1)) for t, freq in document_frequency.items()}
    for ts, w in weights:
        divisor = max(1, math.sqrt(len(ts)))
        for t in ts:
            word_profile[t] += w * idf.get(t, 1) / divisor
    # Only learn labels from a channel when there are several consistent examples.
    channel_labels = {ch: [c for c, n in labels.items() if n >= 3 and n / channel_counts[ch] >= .7]
                      for ch, labels in channel_examples.items() if channel_counts[ch] >= 4}
    # Candidate feedback updates future TOPICS and CHANNELS, not just the same URL.
    # Scale explicit choices above passive viewing even with 3,000 imported items.
    strength = max(4.0, math.sqrt(max(1, quality_count)) * 1.3)
    rating_weights = {'love': 2.0, 'like': 1.0, 'meh': -.3, 'dislike': -1.5, 'neutral': 0}
    for url, state in states.items():
        v = lookup.get(url)
        rating = rating_weights.get(state.get('rating'), 0)
        if not v or not rating or excluded_by_taste(v, taste):
            continue
        w = rating * strength
        for c in item_info(v)['categories']:
            cat[c] += w
        ch = channel_key(v.get('channel', ''))
        if ch:
            channels[ch] += w * .4
            channel_names[ch] = v.get('channel', ch)
        for t in tokens(v.get('title', '')):
            word_profile[t] += w * idf.get(t, 2)
    for c in taste.get('liked_categories', []):
        if c in LABELS:
            cat[c] += strength * 4
    for ch in taste.get('liked_channels', []):
        key = channel_key(ch)
        if key in {channel_key(x) for x in taste.get('blocked_channels', [])}:
            continue
        channels[key] += strength * 2
        channel_names[key] = ch
    positive_total = sum(max(0, x) for x in cat.values()) or 1
    category_profile = {k: round(v / positive_total, 5) for k, v in cat.most_common()}
    magnitude = math.sqrt(sum(v * v for v in word_profile.values())) or 1
    word_profile = {t: v / magnitude for t, v in word_profile.items()}
    top_channels = [{'name': channel_names.get(k, k), 'count': channel_counts.get(k, 0)} for k, v in channels.most_common(12) if v > 0]
    return {
        'categories': category_profile, 'channels': dict(channels), 'channel_names': channel_names,
        'channel_labels': channel_labels, 'tokens': word_profile, 'idf': idf,
        'top_tokens': [t for t, v in sorted(word_profile.items(), key=lambda x: -x[1]) if v > 0][:24],
        'target_duration_seconds': int(median(durations)) if durations else 2400,
        'history_count': len(history), 'usable_history_count': quality_count,
        'feedback_count': len(states), 'states': states, 'taste': taste, 'top_channels': top_channels,
    }


def enriched_info(v: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
    info = dict(item_info(v))
    meta = v.get('metadata') or {}
    if not info['categories'] and 'manual_categories' not in meta:
        inferred = profile.get('channel_labels', {}).get(channel_key(v.get('channel', '')), [])
        if inferred:
            info['categories'] = list(inferred)
            info['method'] = 'channel_examples'
    return info


def matches(info: dict[str, Any], mode: str, category: str) -> bool:
    film = info['content_type'] in {'film', 'series'}
    if mode == 'films':
        return film and (category == 'all' or category in info.get('genres', []))
    if mode == 'saved':
        return True
    if film:  # Hard separation: no automatic trailers in the YouTube selection.
        return False
    cats = set(info['categories'])
    if category == 'all':
        return True
    if category == 'documentary':
        return info['format'] == 'documentary'
    if category == 'science':
        return bool(cats & {'science', 'tech', 'ai'})
    if category == 'mystery':
        return bool(cats & {'mystery', 'horror'})
    if category == 'chill':
        return bool(cats & {'entertainment', 'nature', 'travel', 'food', 'music'}) and not cats & {'horror', 'mystery'}
    return category in cats


def text_contains(text: str, phrases: list[str]) -> bool:
    text = norm(text)
    return any(re.search(r'(?<!\w)' + re.escape(norm(term)) + r'(?!\w)', text) for term in phrases if norm(term))


def get_reason(v: dict[str, Any], info: dict[str, Any], profile: dict[str, Any]) -> str:
    ch = channel_key(v.get('channel', ''))
    if ch and any(ch == channel_key(c) for c in profile['taste'].get('liked_channels', [])):
        return 'Une chaîne que tu as choisie dans tes goûts.'
    if ch and profile['channels'].get(ch, 0) > 1:
        return 'Une chaîne présente dans tes habitudes de visionnage.'
    liked = [c for c in info['categories'] if profile['categories'].get(c, 0) > .04]
    if liked:
        return f"Proche de tes centres d’intérêt : {LABELS[liked[0]].lower()}."
    if not clean_title(v.get('title')):
        return 'Métadonnées à compléter.'
    return 'Une piste à découvrir, en dehors de tes habitudes.'


def make_session(candidates: list[dict[str, Any]], history: list[dict[str, Any]], feedback: list[dict[str, Any]], mood: str = 'auto', target_minutes: int = 105, max_items: int = 8, exploration: float = .22, *, mode: str = 'videos', category: str = 'all', duration_filter: str = 'any', exclude: list[str] | None = None, nonce: str = '', taste: dict[str, Any] | None = None, profile: dict[str, Any] | None = None, order_by: str = 'recommended', published_within: int = 0, selected_categories: list[str] | None = None, moods: list[str] | None = None, new_channels_only: bool = False, query: str = '', from_request: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    # Keep the old call signature for local upgrades, but old moods no longer bypass filters.
    if mood not in {'auto', 'all'} and category == 'all':
        category = {'learn': 'science', 'horror': 'mystery', 'surprise': 'all', 'cinema': 'all'}.get(mood, mood)
        if mood == 'cinema':
            mode = 'films'
    from .discovery import matches_categories, query_relevant, known_channels
    profile = profile or build_profile(history, feedback, candidates, taste)
    known = known_channels(profile)
    selected_categories = selected_categories or []
    moods = moods or []
    taste = taste or profile.get('taste', {})
    states = profile['states']
    seen = {v['url'] for v in history}
    seen_ids = {v.get('youtube_id') for v in history if v.get('youtube_id')}
    excluded = set(exclude or [])
    today = datetime.now().astimezone().date()
    pool = list({v['url']: v for v in (candidates + history if mode == 'saved' else candidates)}.values())
    eligible = []
    for v in pool:
        if not clean_title(v.get('title')) or v['url'] in excluded:
            continue
        meta = v.get('metadata') or {}
        pub = publication(v)
        published = parse_iso(pub['sort_at'])
        if order_by == 'newest' and not published: continue
        if pub['upcoming']: continue
        if published_within and (not published or (datetime.now(timezone.utc)-published).total_seconds() > published_within * 86400): continue
        if meta.get('unavailable'):
            continue
        state = states.get(v['url'], {})
        info = enriched_info(v, profile)
        if not matches_categories(info, mode, selected_categories, category):
            continue
        if mode == 'saved':
            if not state.get('saved'):
                continue
        else:
            if v['url'] in seen or (v.get('youtube_id') and v['youtube_id'] in seen_ids) or state.get('seen') or state.get('rating') == 'dislike':
                continue
            skipped = dt(state.get('not_today'))
            if skipped and skipped.astimezone().date() == today:
                continue
        ch = channel_key(v.get('channel', ''))
        if excluded_by_taste(v, taste, info):
            continue
        if mode != 'saved' and new_channels_only and (not ch or ch in known):
            continue
        if query and not from_request and not query_relevant(v, query):
            continue
        duration = int(v.get('duration_seconds') or 0)
        if mode == 'videos' and duration_filter != 'any':
            if not duration:
                continue
            if duration_filter == 'short' and duration >= 1200:
                continue
            if duration_filter == 'medium' and not 1200 <= duration <= 3600:
                continue
            if duration_filter == 'long' and duration <= 3600:
                continue
        cats = info['categories']
        category_score = sum(profile['categories'].get(c, 0) for c in cats) * 5
        channel_score = math.copysign(min(.65, math.log1p(abs(profile['channels'].get(ch, 0))) * .38), profile['channels'].get(ch, 0))
        ts = tokens(v.get('title', ''))
        denom = math.sqrt(sum(profile['idf'].get(t, 2) ** 2 for t in ts)) or 1
        token_score = sum(profile['tokens'].get(t, 0) * profile['idf'].get(t, 2) for t in ts) / denom * 5
        target = profile.get('target_duration_seconds') or 2400
        duration_score = .4 if not duration else max(-.5, 1 - abs(math.log((duration + 60) / (target + 60)))) * .4
        seed = hashlib.sha256((v['url'] + nonce + str(today)).encode()).digest()
        novelty = int.from_bytes(seed[:4], 'big') / (2**32) * exploration * 1.4
        discovery_bonus = .85 if ch and ch not in known else 0
        mood_bonus = (.5 if 'learn' in moods and (info['format'] == 'documentary' or set(cats) & {'science','history','tech','ai'}) else 0) + (.6 if 'laugh' in moods and 'entertainment' in cats else 0)
        s = category_score + channel_score + token_score + duration_score + novelty + discovery_bonus + mood_bonus + .5
        if state.get('rating') in {'love', 'like'}:
            s += 1.2
        eligible.append((s, v, info, ts))
    selected = []
    used_channels: Counter = Counter()
    used_words: list[set[str]] = []
    covered: set[str] = set()
    unfamiliar_picked = 0
    unfamiliar_available = any(channel_key(v.get('channel','')) not in known and v.get('channel') for _,v,_,_ in eligible)
    limit = len(eligible) if mode == 'saved' else min(12, max_items)
    while eligible and len(selected) < limit:
        best = None
        best_adjusted = -float('inf')
        for index, (s, v, info, ts) in enumerate(eligible):
            ch = channel_key(v.get('channel', ''))
            # One video per known channel identity, in every view (including Newest).
            if mode != 'saved' and ch and used_channels[ch] >= 1:
                continue
            if order_by == 'newest':
                stamp = parse_iso(publication(v)['sort_at']).timestamp()
                if stamp > best_adjusted:
                    best, best_adjusted = index, stamp
                continue
            ch = channel_key(v.get('channel', ''))
            if mode != 'saved' and ch and used_channels[ch] >= 1:
                continue
            similarity = max((len(ts & other) / max(1, len(ts | other)) for other in used_words), default=0)
            uncovered = [c for c in selected_categories if c not in covered and matches(info, mode, c)]
            diversity = 3.5 if uncovered else 0
            # Prefer a mix of familiar and unfamiliar sources, never fill by repeating a channel.
            discovery = 2.5 if unfamiliar_available and ch and ch not in known and unfamiliar_picked < max(1, max_items // 2) else 0
            adjusted = s - (used_channels[ch] * 1.5 if ch else 0) - similarity * 2 + diversity + discovery
            if adjusted > best_adjusted:
                best = index
                best_adjusted = adjusted
        if best is None:
            break
        s, v, info, ts = eligible.pop(best)
        item = dict(v)
        item.update(classification=info, categories=info['categories'], category_labels=[LABELS[c] for c in info['categories']],
                    reason=('Par date de publication'+(' · estimation YouTube.' if publication(v)['approximate'] else '.') if order_by == 'newest' else get_reason(v, info, profile)), is_film=int(info['content_type'] in {'film', 'series'}),
                    saved=bool(states.get(v['url'], {}).get('saved')), rating=states.get(v['url'], {}).get('rating', ''),
                    score=round(best_adjusted, 4))
        selected.append(item)
        used_channels[channel_key(v.get('channel', ''))] += 1
        used_words.append(ts)
        covered.update(c for c in selected_categories if matches(info, mode, c))
        if channel_key(v.get('channel','')) not in known and v.get('channel'): unfamiliar_picked += 1
    return selected, profile
