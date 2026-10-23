"""V8: bounded, rotating topic discovery — never crawl favourite channel feeds.

The user's literal request is preserved. Moods are query hints, not an invented
semantic/AI understanding of the entire video. Every query is exposed in the UI.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .metadata import norm
from .recommender import VIDEO_FILTERS, FILM_FILTERS, matches, tokens
from .preferences import channel_key, phrase_match

MOODS = {'learn': 'Apprendre', 'relax': 'Me détendre', 'laugh': 'Rire',
         'story': 'Une bonne histoire', 'surprise': 'Me surprendre'}
# These are exploratory seeds, NOT statements about the user's personal tastes.
TOPICS = {
    'documentary': ['les coulisses d’une invention documentaire', 'expédition scientifique documentaire', 'restauration patrimoine documentaire', 'fabrication objets documentaire', 'sauvetage extraordinaire documentaire', 'documentaire métiers insolites'],
    'science': ['espace découvertes scientifiques vulgarisation', 'comment fonctionne notre mémoire science', 'histoire informatique invention', 'robotique démonstration science', 'exploration océans recherche scientifique', 'physique expériences explication'],
    'mystery': ['énigme résolue enquête documentaire', 'archives enquête historique expliquée', 'lost media histoire recherche', 'archéologie découverte énigme résolue', 'mystère scientifique explication', 'enquête histoire objet disparu'],
    'gaming': ['histoire création jeu vidéo', 'speedrun record expliqué', 'jeu vidéo indépendant découverte', 'coulisses développement jeu vidéo', 'défi jeux vidéo', 'documentaire communauté gaming'],
    'chill': ['aventure voyage immersion', 'restauration objet atelier', 'découverte lieu insolite', 'cuisine voyage découverte', 'nature balade forêt', 'création objet artisanat'],
    'entertainment': ['défi original entre amis', 'on teste inventions insolites', 'jeu collectif humour', 'expérience drôle divertissement', 'concept original divertissement', 'défi créatif équipe'],
    'history': ['histoire expédition oubliée', 'archéologie découverte civilisation', 'histoire invention méconnue', 'archives histoire quotidienne', 'histoire construction monument', 'histoire aventure maritime'],
    'nature': ['animaux comportements étonnants documentaire', 'forêt écosystème documentaire', 'océans exploration documentaire', 'nature vie sauvage découverte', 'insectes macro documentaire', 'montagnes faune documentaire'],
    'travel': ['voyage train aventure', 'découverte île voyage', 'expédition randonnée voyage', 'voyage rencontre artisan', 'voyage route isolée', 'ville méconnue voyage'],
    'cinema': ['effets spéciaux coulisses cinéma', 'mise en scène analyse cinéma', 'histoire tournage cinéma', 'décor fabrication cinéma', 'musique film analyse cinéma', 'court métrage making of cinéma'],
    'music': ['création musique coulisses', 'instrument fabrication musique', 'musique histoire morceau', 'concert session découverte', 'composition musique explication', 'musique technique studio'],
    'sport': ['sport parcours aventure documentaire', 'record sportif expliqué', 'coulisses compétition sport', 'sport discipline découverte', 'préparation défi sportif', 'sport histoire exploit'],
    'auto': ['restauration voiture atelier', 'automobile invention mécanique', 'essai voiture insolite', 'moteur fonctionnement mécanique', 'voiture ancienne histoire', 'automobile conception coulisses'],
    'business': ['entreprise fabrication coulisses', 'histoire invention entreprise', 'artisan création entreprise', 'entrepreneuriat retour expérience', 'entreprise reconversion métier', 'fabrication locale entreprise'],
    'food': ['cuisine découverte spécialité', 'gastronomie technique artisan', 'cuisine défi recette', 'fermentation cuisine expérience', 'cuisine voyage terroir', 'pâtisserie coulisses fabrication'],
    'art': ['art création coulisses', 'restauration peinture atelier', 'sculpture fabrication découverte', 'photographie technique découverte', 'animation création coulisses', 'art dessin défi créatif'],
}
HINTS = {'learn': 'explication', 'relax': 'découverte', 'laugh': 'humour',
         'story': 'histoire racontée', 'surprise': ''}
CATEGORY_WORDS = {'documentary': 'documentaire', 'science': 'science', 'mystery': 'enquête',
                  'gaming': 'jeux vidéo', 'chill': 'découverte', 'entertainment': 'divertissement',
                  'history': 'histoire', 'nature': 'nature', 'travel': 'voyage', 'cinema': 'cinéma',
                  'music': 'musique', 'sport': 'sport', 'auto': 'automobile', 'business': 'entreprise',
                  'food': 'cuisine', 'art': 'art'}
DEFAULT_SPREAD = ['gaming', 'entertainment', 'documentary', 'science', 'travel', 'nature', 'history', 'art', 'food']
CATEGORY_ALIASES = {'ai': 'science', 'tech': 'science', 'horror': 'mystery'}

class Intent(BaseModel):
    categories: list[str] = Field(default_factory=list, max_length=6)
    moods: list[str] = Field(default_factory=list, max_length=3)
    query: str = Field(default='', max_length=200)
    new_channels_only: bool = False
    duration_filter: Literal['any', 'short', 'medium', 'long'] = 'any'
    order_by: Literal['recommended', 'newest'] = 'recommended'
    published_within: Literal[0, 7, 30] = 0
    mode: Literal['videos', 'films'] = 'videos'

    @field_validator('query')
    @classmethod
    def clean_query(cls, value: str) -> str:
        return re.sub(r'\s+', ' ', value).strip()

    @field_validator('categories', 'moods')
    @classmethod
    def unique(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(values))


def validate_intent(intent: Intent) -> Intent:
    filters = FILM_FILTERS if intent.mode == 'films' else VIDEO_FILTERS
    if any(c not in filters or c == 'all' for c in intent.categories):
        raise ValueError('Catégorie inconnue.')
    if any(m not in MOODS for m in intent.moods):
        raise ValueError('Envie inconnue.')
    return intent


def intent_from_payload(payload) -> Intent:
    d = payload.model_dump() if hasattr(payload, 'model_dump') else dict(payload)
    if not d.get('categories') and d.get('category', 'all') != 'all':
        d['categories'] = [d['category']]
    d['duration_filter'] = d.get('duration_filter') or 'any'
    d['mode'] = 'films' if d.get('mode') == 'films' else 'videos'
    return validate_intent(Intent.model_validate(d))


def known_channels(profile: dict[str, Any]) -> set[str]:
    # History channels and explicit favourites count as familiar; no unsupported
    # inference about the themes of a named channel is introduced here.
    return set(profile.get('channels', {})) | {channel_key(c) for c in profile.get('taste', {}).get('liked_channels', [])}


def matches_categories(info: dict[str, Any], mode: str, categories: list[str], category: str = 'all') -> bool:
    return any(matches(info, mode, c) for c in categories) if categories else matches(info, mode, category)


def query_relevant(item: dict[str, Any], query: str) -> bool:
    """A local fallback when no source search is available; not a semantic LLM."""
    terms = tokens(query)
    if not terms:
        return True
    meta = item.get('metadata') or {}
    content = norm(' '.join([str(item.get('title', '')), str(item.get('channel', '')),
                            str(meta.get('description', ''))[:3000], ' '.join(map(str, meta.get('keywords', [])[:60]))]))
    return sum(bool(re.search(r'(?<!\w)' + re.escape(t) + r'(?!\w)', content)) for t in terms) >= max(1, (len(terms) + 1) // 2)


def plan_queries(profile: dict[str, Any], intent: Intent, turn: int) -> list[dict[str, str]]:
    validate_intent(intent)
    taste = profile.get('taste', {})
    if intent.mode == 'films':
        genres = {'thriller': 'thriller', 'horror': 'horreur', 'scifi': 'science fiction', 'comedy': 'comédie', 'animation': 'animation'}
        cats = intent.categories or ['all']
        queries = [{'query': f'{intent.query or "film série"} {genres.get(c, "")} bande annonce officielle français'.replace('  ', ' ').strip(), 'kind': 'film', 'category': c} for c in cats]
        return [{**q, 'order_by': intent.order_by} for q in queries[:6]]
    blocked = set(taste.get('blocked_categories', []))
    # Don't choose broad science if all underlying topics have been explicitly blocked.
    def allowed(cat):
        if cat in blocked: return False
        if cat == 'science' and {'science', 'tech', 'ai'} <= blocked: return False
        return cat in TOPICS
    cats = list(intent.categories)
    if not cats and not intent.query:
        explicit = [CATEGORY_ALIASES.get(c, c) for c in taste.get('liked_categories', [])]
        passive = [CATEGORY_ALIASES.get(c, c) for c, weight in profile.get('categories', {}).items() if weight > 0]
        # At most one profile topic per plan. The remaining topics rotate across
        # fields instead of repeating the largest channel in imported history.
        personal = list(dict.fromkeys(c for c in explicit + passive if allowed(c)))
        spread = DEFAULT_SPREAD[turn % len(DEFAULT_SPREAD):] + DEFAULT_SPREAD[:turn % len(DEFAULT_SPREAD)]
        cats = list(dict.fromkeys(([personal[turn % len(personal)]] if personal else []) + [c for c in spread if allowed(c)]))[:4]
    cats = [c for c in cats if allowed(c)]
    hints = [HINTS[m] for m in intent.moods if HINTS[m]]
    result: list[dict[str, str]] = []
    if intent.query:
        result.append({'query': intent.query, 'kind': 'video', 'category': ''})
        for i, c in enumerate(cats):
            hint = hints[i % len(hints)] if hints else ''
            extra = ' '.join(x for x in [CATEGORY_WORDS[c], hint] if x and norm(x) not in norm(intent.query))
            q = f'{intent.query} {extra} français'.strip()
            result.append({'query': q, 'kind': 'video', 'category': c})
        if not cats and hints:
            result += [{'query': f'{intent.query} {h} français', 'kind': 'video', 'category': ''} for h in hints]
    else:
        # Round robin: at least one query per requested theme; never let the first
        # selected category consume the whole 6-query budget.
        for offset in range(2):
            for i, c in enumerate(cats):
                seeds = TOPICS[c]
                q = seeds[(turn + offset + i) % len(seeds)]
                hint = hints[(i + offset) % len(hints)] if hints else ''
                if hint and norm(hint) not in norm(q): q += ' ' + hint
                result.append({'query': q + ' français', 'kind': 'video', 'category': c})
                if len(result) >= 6: break
            if len(result) >= 6: break
    seen = set()
    unique = []
    for q in result:
        text = re.sub(r'\s+', ' ', q['query']).strip()[:240]
        if not text or text in seen: continue
        # Do not auto-generate a blocked topic. A manually entered query still
        # goes through the normal result exclusions and never overrides them.
        if not intent.query and phrase_match(text, taste.get('blocked_topics', [])): continue
        seen.add(text)
        unique.append({**q, 'query': text, 'order_by': 'newest' if intent.order_by == 'newest' or (len(unique) + turn) % 3 == 2 else 'recommended'})
    return unique[:6]
