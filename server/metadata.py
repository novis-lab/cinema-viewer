"""Metadata hygiene and a local, explainable multi-label classifier.

No YouTube Data API, no remote inference. Uncertain items remain unclassified.
"""
from __future__ import annotations

import html
import re
import unicodedata
from functools import lru_cache
from typing import Any
from urllib.parse import parse_qs, urlparse

VERSION = 8
ID_RE = re.compile(r"^[a-zA-Z0-9_-]{11}$")
TIME_RE = re.compile(r"\b\d{1,3}:\d{2}(?::\d{2})?\b")
OVERLAY_RE = re.compile(r"en cours de lecture|now playing|currently playing|lire la video|play video|watch later|a regarder plus tard", re.I)


def norm(value: str) -> str:
    value = unicodedata.normalize('NFKD', str(value or '').lower())
    return re.sub(r'\s+', ' ', ''.join(c for c in value if not unicodedata.combining(c))).strip()


def clean_title(value: Any) -> str:
    text = re.sub(r'[\u200b-\u200f\ufeff]', '', html.unescape(str(value or '')))
    text = re.sub(r'\s+', ' ', text).strip()
    if not text or len(text) > 700:
        return ''
    # Thumbnail accessibility labels are NOT video titles. Never invent a replacement.
    residue = OVERLAY_RE.sub('', norm(text))
    residue = TIME_RE.sub('', residue).strip(' -|·•:.,')
    if not re.search(r'[a-z\u0400-\uffff]', residue) or norm(text) in {
        'youtube', 'video', 'titre indisponible', 'private video', 'deleted video',
        'video privee', 'video supprimee', 'en direct', 'live', 'shorts',
    }:
        return ''
    if OVERLAY_RE.search(norm(text)) and TIME_RE.search(text):
        # A title polluted by both a duration and a player status needs a fresh lookup.
        return ''
    return text[:500]


def youtube_id(url: str, supplied: str = '') -> str:
    if ID_RE.fullmatch(str(supplied or '')):
        return supplied
    try:
        u = urlparse(str(url or ''))
        if u.hostname == 'youtu.be':
            vid = u.path.strip('/').split('/')[0]
        elif u.hostname in {'www.youtube.com', 'youtube.com', 'm.youtube.com', 'www.youtube-nocookie.com'}:
            vid = parse_qs(u.query).get('v', [''])[0]
            if not vid and u.path.startswith(('/shorts/', '/embed/')):
                vid = u.path.split('/')[2]
        else:
            return ''
        return vid if ID_RE.fullmatch(vid) else ''
    except (ValueError, IndexError):
        return ''


def canonical_url(url: str, supplied: str = '') -> str:
    vid = youtube_id(url, supplied)
    return f'https://www.youtube.com/watch?v={vid}' if vid else (url if str(url).startswith('film://') else '')


LABELS = {
    'ai': 'Intelligence artificielle', 'tech': 'Informatique', 'science': 'Sciences & espace',
    'history': 'Histoire', 'gaming': 'Jeux vidéo', 'mystery': 'Mystères & enquêtes',
    'horror': 'Horreur', 'nature': 'Nature & animaux', 'travel': 'Voyage & découverte',
    'entertainment': 'Divertissement', 'cinema': 'Culture cinéma', 'music': 'Musique',
    'business': 'Entrepreneuriat', 'sport': 'Sport', 'auto': 'Auto & mécanique',
    'food': 'Cuisine', 'art': 'Art & création',
}
LEXICON = {
    'ai': ['intelligence artificielle', 'artificial intelligence', 'ia', 'llm', 'gpt', 'chatgpt', 'claude code', 'openai', 'machine learning', 'reseau neuronal', 'jev', 'generative ai'],
    'tech': ['informatique', 'ordinateur', 'programmation', 'programming', 'python', 'linux', 'windows', 'cybersecurite', 'cyberattaque', 'cybersecurity', 'hacking', 'hackers', 'logiciel', 'wordpress', 'semiconducteur', 'processeur', 'technologie', 'smartphone'],
    'science': ['science', 'sciences', 'scientifique', 'astronomie', 'espace', 'univers', 'galaxie', 'galaxies', 'trou noir', 'trous noirs', 'quantique', 'physique', 'mathematiques', 'biologie', 'cosmos', 'nasa', 'astrophysique', 'spatial', 'space', 'black hole', 'mars', 'planete', 'planetes'],
    'history': ['histoire', 'historique', 'history', 'guerre mondiale', 'guerres mondiales', 'antiquite', 'archeologie', 'archeologue', 'moyen age', 'medieval', 'napoleon', 'empire romain', 'rome antique', 'pharaon', 'pharaons', 'civilisation', 'civilisations', '1940', '1944', '1945'],
    'gaming': ['jeu video', 'jeux video', 'video game', 'video games', 'gaming', 'gameplay', 'nintendo', 'playstation', 'xbox', 'zelda', 'pokemon', 'mario', 'minecraft', 'speedrun', 'retrogaming', 'elden ring', 'gta', 'steam', 'ubisoft', 'rockstar games', 'let s play', 'baldur', 'switch 2'],
    'mystery': ['mystere', 'mysteres', 'mystery', 'inexplique', 'inexpliquee', 'paranormal', 'enigme', 'enigmes', 'iceberg', 'lost media', 'ovnis', 'ovni', 'ufologie', 'ufo', 'enquete criminelle', 'affaire criminelle', 'true crime', 'disparition', 'disparitions', 'serial killer', 'meurtre'],
    'horror': ['horreur', 'horror', 'horrifique', 'terrifiant', 'terrifiante', 'creepypasta', 'fantome', 'fantomes', 'backrooms', 'maison hantee', 'epouvante'],
    'nature': ['nature', 'animaux', 'animal', 'animalier', 'animaliere', 'faune', 'flore', 'ocean', 'oceans', 'foret', 'forets', 'biodiversite', 'sauvage', 'wildlife', 'requin', 'baleine', 'dauphin', 'ecosysteme'],
    'travel': ['voyage', 'voyager', 'travel', 'aventure', 'expedition', 'road trip', 'vanlife', 'randonnee', 'tour du monde', 'exploration', 'visiter', 'escapade'],
    'entertainment': ['humour', 'humor', 'comedy', 'drole', 'defi', 'challenge', 'fou rire', 'divertissement', 'stand up', 'stand-up', 'vlog', 'cache cache', 'qui est l imposteur', 'reaction', 'on teste'],
    'cinema': ['cinema', 'cinematographique', 'film', 'films', 'movie', 'movies', 'cineaste', 'realisateur', 'realisatrice', 'tarantino', 'hitchcock', 'kubrick', 'critique cinema', 'mise en scene'],
    'music': ['musique', 'music', 'concert', 'guitare', 'piano', 'symphonie', 'orchestre', 'album', 'rap', 'chanson', 'chanteur', 'chanteuse', 'batterie acoustique'],
    'business': ['entrepreneur', 'entrepreneuriat', 'startup', 'start up', 'business', 'freelance', 'marketing', 'commerce', 'saas', 'entreprise'],
    'sport': ['sport', 'sportif', 'football', 'basket', 'rugby', 'tennis', 'cyclisme', 'nba', 'vtt', 'marathon', 'olympique', 'surf', 'escalade'],
    'auto': ['automobile', 'voiture', 'voitures', 'mecanique', 'moteur', 'moteurs', 'ferrari', 'porsche', 'formule 1', 'rallye', 'motocycle', 'moto', 'vilebrequin'],
    'food': ['cuisine', 'culinaire', 'recette', 'gastronomie', 'patisserie', 'cooking', 'street food', 'restaurant'],
    'art': ['art', 'artiste', 'peinture', 'dessin', 'sculpture', 'photographie', 'illustration', 'design graphique', 'architecture'],
}
PATTERNS = {key: tuple(re.compile(r'(?<!\w)' + re.escape(norm(word)).replace(r'\ ', r'[\s\-]+') + r'(?!\w)') for word in words) for key, words in LEXICON.items()}
DOCUMENTARY = re.compile(r'\b(documentaire|documentary|reportage|reportages|enquete|investigation|documentaries)\b')
TRAILER = re.compile(r'\b(bande[ -]?annonce|official trailer|trailer officiel|teaser officiel|official teaser|trailer)\b')
FULL_FILM = re.compile(r'\b(film complet|full movie|integralite du film)\b')
REVIEW = re.compile(r'\b(analyse|critique|review|reaction|decryptage|decrypte|explained|breakdown)\b')
SERIES = re.compile(r'\b(serie|series|saison|season|episode)\b')
FILM_GENRES = {
    'thriller': ['thriller', 'policier', 'crime', 'suspense'],
    'horror': ['horreur', 'horror', 'epouvante', 'horrifique'],
    'scifi': ['science fiction', 'science-fiction', 'sci-fi', 'scifi'],
    'comedy': ['comedie', 'comedy'],
    'animation': ['animation', 'anime', 'pixar'],
}


@lru_cache(maxsize=24000)
def lexical_categories(text: str) -> tuple[str, ...]:
    text = norm(text)
    return tuple(k for k, pats in PATTERNS.items() if any(p.search(text) for p in pats))


def classify(item: dict[str, Any]) -> dict[str, Any]:
    meta = item.get('metadata') or {}
    title = clean_title(meta.get('source_title')) or clean_title(item.get('title'))
    desc = str(meta.get('description') or '')[:1800]
    keywords = meta.get('keywords') or []
    if not isinstance(keywords, list):
        keywords = []
    body = f"{title} {' '.join(str(x) for x in keywords[:35])} {desc}"
    cats = set(lexical_categories(body))
    title_norm = norm(title)
    body_norm = norm(body)
    youtube_category = norm(meta.get('youtube_category') or '')
    # Broad publisher-provided categories supplement, but never override, the title.
    official_map = {'gaming': 'gaming', 'science & technology': 'tech', 'pets & animals': 'nature', 'music': 'music', 'sports': 'sport', 'autos & vehicles': 'auto', 'travel & events': 'travel', 'comedy': 'entertainment', 'entertainment': 'entertainment', 'divertissement': 'entertainment', 'jeux vidéo': 'gaming'}
    if youtube_category in official_map:
        cats.add(official_map[youtube_category])
    manual = meta.get('manual_categories')
    if isinstance(manual, list):
        cats = {c for c in manual if c in LABELS}
    is_review = bool(REVIEW.search(title_norm))
    trailer = bool(TRAILER.search(title_norm)) and not is_review
    full_film = bool(FULL_FILM.search(title_norm)) and not is_review
    is_game = 'gaming' in cats and (bool(set(lexical_categories(title)) & {'gaming'}) or youtube_category == 'gaming')
    manual_film = bool(meta.get('manual_film'))
    is_film = manual_film or ((trailer or full_film) and not is_game)
    if meta.get('manual_type') in {'video', 'film'}:
        is_film = meta['manual_type'] == 'film'
    kind = 'series' if is_film and SERIES.search(title_norm) else ('film' if is_film else 'video')
    fmt = 'trailer' if trailer else ('feature' if full_film else ('documentary' if DOCUMENTARY.search(body_norm) else 'video'))
    if manual_film:
        fmt = 'trailer'
    if meta.get('manual_format') in {'video', 'documentary', 'trailer'}:
        fmt = meta['manual_format']
    genres = [key for key, words in FILM_GENRES.items() if any(re.search(r'(?<!\w)' + re.escape(norm(word)) + r'(?!\w)', body_norm) for word in words)] if is_film else []
    if isinstance(meta.get('manual_genres'), list):
        genres = [g for g in meta['manual_genres'] if g in FILM_GENRES]
    return {'categories': sorted(cats), 'content_type': kind, 'format': fmt, 'genres': genres, 'method': 'manual' if manual is not None else ('metadata' if keywords or desc else 'title'), 'version': VERSION}


def normalize_item(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize without treating a scraped card as a watch event."""
    out = dict(item)
    meta = dict(item.get('metadata') or {})
    url = canonical_url(str(item.get('url') or ''), str(item.get('youtube_id') or ''))
    if not url:
        return None
    vid = youtube_id(url)
    raw = clean_title(meta.get('source_title')) or clean_title(item.get('title'))
    out.update(url=url, youtube_id=vid, title=raw, metadata=meta)
    meta['needs_metadata'] = not bool(raw)
    meta['title_status'] = 'valid' if raw else 'pending'
    if not raw and item.get('title'):
        meta.setdefault('legacy_bad_title', str(item['title'])[:500])
    out['channel'] = re.sub(r'\s+', ' ', str(item.get('channel') or '')).strip()[:200]
    thumb = str(item.get('thumbnail') or '')
    # Do not let untrusted scraped metadata point a local client at arbitrary hosts.
    try:
        host = urlparse(thumb).hostname or ''
    except ValueError:
        host = ''
    if not (thumb.startswith('https://') and (host.endswith('.ytimg.com') or host in {'i.ytimg.com', 'img.youtube.com'})):
        thumb = f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg' if vid else ''
    out['thumbnail'] = thumb
    try:
        duration = int(float(item.get('duration_seconds') or 0))
    except (TypeError, ValueError, OverflowError):
        duration = 0
    out['duration_seconds'] = duration if 0 < duration <= 86400 else None
    info = classify(out)
    meta['classification'] = info
    out['is_film'] = int(info['content_type'] in {'film', 'series'})
    out['film_title'] = clean_title(item.get('film_title')) if out['is_film'] else ''
    trailer_url = canonical_url(str(item.get('trailer_url') or ''))
    out['trailer_url'] = trailer_url if out['is_film'] else ''
    if out['is_film'] and info['format'] == 'trailer' and vid:
        out['trailer_url'] = url
    if out['is_film'] and not out['film_title']:
        # Keep the actual video title in title; a separate label is used for films.
        out['film_title'] = re.split(r'\s+[|–—]\s+|\s*\b[Bb]ande[- ]annonce|\s*\b[Oo]fficial [Tt]railer', raw, maxsplit=1)[0].strip(' -:') or raw
    return out
