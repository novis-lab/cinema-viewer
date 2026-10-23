import pytest
from server.metadata import clean_title,classify,lexical_categories,normalize_item,canonical_url
from conftest import video

@pytest.mark.parametrize('title',['50:31 50:31 En cours de lecture','23:06','52:41 Now playing','En cours de lecture','Private video',''])
def test_bad_title_quarantined(title):
    v=video(1,title);assert v['title']=='';assert v['metadata']['needs_metadata']

@pytest.mark.parametrize('title',['Les secrets de l’intelligence artificielle','Un documentaire sur l’univers','Histoire du jeu vidéo','L’ÉTÉ & LE CINÉMA'])
def test_true_title_preserved(title):assert clean_title(title)==title

def test_substrings_not_topics():
    assert 'ai' not in lexical_categories('Un mariage social, rien de spécial')
    assert 'art' not in lexical_categories('Une partie de cartes')
    assert 'ai' in lexical_categories('Une enquête sur l’IA')

def test_video_film_review_game_distinction():
    assert video(1,'Un film thriller — Bande-annonce officielle')['is_film']
    assert video(2,'Les mystères : documentaire complet')['is_film']==0
    assert video(3,'Analyse de la bande-annonce du film Alien')['is_film']==0
    assert video(4,'Nintendo Zelda Official Trailer')['is_film']==0
    assert video(5,'Un vieux film complet')['trailer_url']==''
    assert video(6,'Une nouvelle série Saison 2 Official Trailer')['metadata']['classification']['content_type']=='series'

def test_stale_v4_film_flag_ignored():assert video(1,'Une conférence Python',is_film=1,film_title='Python')['is_film']==0

def test_manual_category_wins():
    v=video(1,'Mon reportage sur les insectes',metadata={'manual_categories':['gaming'],'manual_format':'documentary','manual_type':'video'})
    assert v['metadata']['classification']['categories']==['gaming']
    assert v['metadata']['classification']['format']=='documentary'

def test_canonical_safe_url():
    assert canonical_url('https://youtu.be/test0000001?t=10')=='https://www.youtube.com/watch?v=test0000001'
    assert canonical_url('http://localhost:9999/watch?v=test0000001')==''
    assert video(1,thumbnail='http://127.0.0.1/secrets')['thumbnail'].startswith('https://i.ytimg.com/')

def test_official_category_without_assumed_query():
    v=video(1,'Un titre sans thème',metadata={'youtube_category':'Gaming','discovery_query':'film horreur'})
    assert v['is_film']==0;assert v['metadata']['classification']['categories']==['gaming']
