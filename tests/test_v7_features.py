"""V7 regression tests. All datasets synthetic, no YouTube network."""
import json
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from conftest import video
from server import db
from server.publication import publication, merge_publication
from test_v6_library import cp

NOW=datetime(2026,9,23,20,0,tzinfo=timezone.utc)

def dated(n, date=None, **extra):
    return video(n, metadata={**({'published_at':date,'published_source':'youtube_microformat'} if date else {}), **extra})

def test_exact_publication_and_precision_not_import_time():
    item=dated(1,'2026-09-20')
    item['first_seen']='2026-09-23T20:00:00Z'
    p=publication(item, NOW)
    assert p['date']=='2026-09-20' and p['precision']=='day' and not p['approximate']
    assert publication(dated(2), NOW)['sort_at'] is None
    assert publication(dated(3, '2026-02-31'), NOW)['date'] is None

def test_relative_publication_never_fabricates_calendar_date():
    p=publication(dated(1,published_label='il y a 3 jours',published_observed_at=NOW.isoformat()), NOW)
    assert p['date'] is None and p['approximate'] and p['sort_at'].startswith('2026-09-20')
    p=publication(dated(1,published_label='2 hours ago',published_observed_at=NOW.isoformat()), NOW)
    assert p['sort_at'].startswith('2026-09-23T18:00:00')
    assert publication(dated(1,published_label='1 234 vues',published_observed_at=NOW.isoformat()),NOW)['sort_at'] is None
    assert publication(dated(1,published_label='il y a 3 jours'),NOW)['sort_at'] is None

def test_metadata_merge_preserves_best_publication():
    old={'published_at':'2026-09-20','published_source':'youtube_microformat'}
    merged=merge_publication(old,{'published_at':'','published_source':'','published_label':'il y a 3 jours'})
    assert merged['published_at']==old['published_at'] and merged['published_source']==old['published_source']
    assert merge_publication(old,{'published_at':'invalid'})['published_at']==old['published_at']

def test_recent_sort_is_publication_not_import_or_channel_score(client):
    items=[dated(1,'2026-09-01'),dated(2,'2026-09-22'),dated(3,'2026-09-15'),dated(4)]
    items[0]['channel']='Ego'
    client.post('/api/import/candidates',json={'items':items})
    result=client.post('/api/session/generate',json={'order_by':'newest'}).json()['items']
    assert [x['url'] for x in result]==[items[i]['url'] for i in [1,2,0]]
    assert result[0]['publication']['date']=='2026-09-22'

def test_date_window_excludes_unknown_old_and_upcoming(client):
    today=datetime.now(timezone.utc)
    d=lambda days:(today-timedelta(days=days)).isoformat()
    items=[dated(1,d(1)),dated(2,d(9)),dated(3,d(40)),dated(4),dated(5,d(-4))]
    client.post('/api/import/candidates',json={'items':items})
    for days,expected in [(7,[0]),(30,[0,1])]:
        result=client.post('/api/session/generate',json={'order_by':'newest','published_within':days}).json()['items']
        assert [x['url'] for x in result]==[items[i]['url'] for i in expected]
    assert client.post('/api/session/generate',json={'published_within':2}).status_code==422

def test_newest_keeps_blocklist_and_video_only(client):
    items=[dated(1,'2026-09-20'),dated(2,'2026-09-21'),dated(3,'2026-09-22')]
    items[1]['channel']='LEGEND';items[2]['title']='Alien — Bande-annonce officielle'
    client.post('/api/import/candidates',json={'items':items})
    result=client.post('/api/session/generate',json={'order_by':'newest'}).json()['items']
    assert [v['url'] for v in result]==[items[0]['url']]

def test_recent_survives_last_completed_and_dismiss_keeps_history(client):
    now=int(time.time()*1000)-5000
    for n in range(1,4):client.post('/api/playback',json=cp(video(n),n*100,at=now+n))
    client.post('/api/playback',json=cp(video(4),1800,ended=True,at=now+4))
    result=client.get('/api/playback/recent').json()
    assert result['item'] is None
    assert [v['url'] for v in result['items']]==[video(n)['url'] for n in [3,2,1]]
    client.post('/api/playback/dismiss',json={'url':video(3)['url']})
    assert len(client.get('/api/playback/recent').json()['items'])==2
    assert client.get('/api/history').json()['total']==4
    assert client.get('/api/history?status=in_progress').json()['total']==3
    time.sleep(.01)
    client.post('/api/playback',json=cp(video(3),410,at=int(time.time()*1000)))
    assert client.get('/api/playback/recent').json()['items'][0]['progress']['position_seconds']==410

def test_playback_stores_publication_and_does_not_confuse_watchdate(client):
    v=dated(1,'2023-02-01')
    client.post('/api/playback',json=cp(v))
    h=client.get('/api/history').json()['items'][0]
    assert h['publication']['date']=='2023-02-01'
    assert h['progress']['updated_at'][:4] != '2023'

def test_watch_ratings_are_reversible_and_do_not_delete_progress(client):
    v=video(1);client.post('/api/playback',json=cp(v,801))
    for rating in ['like','meh','dislike','neutral']:
        assert client.post('/api/feedback',json={'url':v['url'],'action':rating}).is_success
        h=client.get('/api/history').json()['items'][0]
        assert h['progress']['position_seconds']==801 and h['rating']==rating
    for action,expected in [('save',True),('unsave',False)]:
        client.post('/api/feedback',json={'url':v['url'],'action':action})
        assert bool(client.get('/api/history').json()['items'][0]['saved'])==expected

def test_a11y_validation_roundtrip_does_not_change_taste(client):
    before=client.get('/api/settings').json()['taste']
    a={'text_size':'extra','high_contrast':True,'motion':'reduce','captions':True,'hover_selection':False,'keyboard_shortcuts':True,'edge_peek':True,'pip_return':False}
    r=client.post('/api/settings',json={'accessibility':a}).json()
    assert r['accessibility']==a and r['taste']==before
    assert client.get('/api/settings').json()['accessibility']==a
    assert client.post('/api/settings',json={'accessibility':{'text_size':'400%'}}).status_code==400

def test_newest_selection_restores_with_no_regeneration(client):
    v=dated(1,'2026-09-20');client.post('/api/import/candidates',json={'items':[v]})
    client.post('/api/viewer-state',json={'urls':[v['url']],'order_by':'newest','published_within':7,'selected_url':v['url'],'client_at':int(time.time()*1000)})
    r=client.get('/api/viewer-state').json()
    assert r['state']['order_by']=='newest' and r['state']['published_within']==7
    assert r['items'][0]['publication']['date']=='2026-09-20'

def test_date_repair_is_bounded_deduplicated_and_metadata_only(client):
    v=video(1);client.post('/api/import/candidates',json={'items':[v,dated(2,'2026-09-20')]})
    client.post('/api/playback',json=cp(v,500))
    assert client.post('/api/metadata/request',json={'urls':[v['url'],v['url'],video(2)['url']]}).json()['queued']==1
    assert client.post('/api/metadata/request',json={'urls':[v['url']]}).json()['queued']==0
    job=client.get('/api/jobs/next?client_version=0.8.0').json()['job']
    assert job['kind']=='metadata_repair'
    client.post('/api/jobs/metadata-result',json={'job_id':job['id'],'items':[dated(1,'2026-09-21')]})
    result=client.get('/api/metadata/video',params={'url':v['url']}).json()['item']
    assert result['publication']['date']=='2026-09-21' and result['progress']['position_seconds']==500
    assert client.post('/api/metadata/request',json={'urls':[v['url']]}).json()['queued']==0

def test_newest_discovery_requests_sort_and_not_home_feed(client):
    request=client.post('/api/discovery/request',json={'order_by':'newest'}).json()
    with db.connect() as c:
        jobs=[dict(row) for row in c.execute('SELECT * FROM jobs')]
    assert jobs and all(x['kind']!='home_scan' for x in jobs)
    assert all(json.loads(x['payload_json'])['order_by']=='newest' for x in jobs)
    second=client.post('/api/discovery/request',json={'order_by':'recommended'}).json()
    assert second['request_id']!=request['request_id']

def test_v7_backup_once_before_touching_existing_data(client):
    v=video(1);client.post('/api/import/history',json={'items':[v]});client.post('/api/playback',json=cp(v,710))
    client.post('/api/feedback',json={'url':v['url'],'action':'love'})
    with db.connect() as c:
        c.execute("DELETE FROM settings WHERE key='_v8_migration'")
        before=[tuple(r) for r in c.execute('SELECT * FROM videos')]
    db.init_db();db.init_db()
    assert len(list((db.DATA_DIR/'backups').glob('before-v8-*')))==1
    with db.connect() as c:assert before==[tuple(r) for r in c.execute('SELECT * FROM videos')]
    assert client.get('/api/playback/recent').json()['items'][0]['rating']=='love'

def test_exact_dates_survive_later_card_scrapes(client):
    client.post('/api/import/candidates',json={'items':[dated(1,'2026-09-20')]})
    client.post('/api/import/candidates',json={'items':[dated(1,published_at='',published_label='il y a 3 jours')]})
    r=client.get('/api/metadata/video',params={'url':video(1)['url']}).json()['item']
    assert r['publication']['date']=='2026-09-20'


def test_film_date_is_trailer_publication_not_theatrical_release(client):
    r=client.post('/api/films',json={'title':'Un film de test','year':1999}).json()
    job=client.get('/api/jobs/next?client_version=0.8.0').json()['job']
    response=client.post('/api/jobs/trailer-result',json={'job_id':job['id'],'film_title':'Un film de test','trailer_url':video(22)['url'],'duration_seconds':132,'metadata':{'published_at':'2026-09-20','published_source':'youtube_publish_date'}})
    assert response.status_code==200
    result=client.get('/api/metadata/video',params={'url':r['url']}).json()['item']
    assert result['publication']['date']=='2026-09-20' and result['metadata']['year']==1999


def test_release_versions_assets_and_new_player_commands():
    root=Path(__file__).resolve().parents[1]
    assert (root/'VERSION').read_text().strip()=='0.8.0'
    assert json.loads((root/'extension/manifest.json').read_text())['version']=='0.8.0'
    assert "startsWith('0.8.')" in (root/'extension/popup.js').read_text()
    html=(root/'web/index.html').read_text()
    for asset in ['features.js','floating.js','app.js','player.js','storage.js']:
        assert f'/assets/{asset}?v=0.8.0' in html and (root/'web/assets'/asset).is_file()
    assert 'id="watchRoom"' in html and 'id="watchFeedbackStatus"' in html
    assert 'id="freshnessFilter"' in html and 'id="resumeShelf"' in html
