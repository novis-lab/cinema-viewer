import json
import time
from datetime import datetime, timedelta, timezone

from conftest import video
from server import db, main


def cp(v, position=73, played=12, ended=False, at=None):
    return dict(item=v, position_seconds=position, duration_seconds=1800, played_seconds=played,
                ended=ended, origin='cinema', client_at=at or int(time.time()*1000))


def test_checkpoint_is_position_not_elapsed_and_accepts_backwards_seek(client):
    v=video(1)
    now=int(time.time()*1000)
    assert client.post('/api/playback',json=cp(v,1200,8,at=now)).json()['recorded']
    result=client.get('/api/playback/recent').json()['item']
    assert result['progress']['position_seconds']==1200
    assert result['watched_seconds']==8
    client.post('/api/playback',json=cp(v,60,20,at=now+1))
    assert client.get('/api/playback/recent').json()['item']['progress']['position_seconds']==60
    stale=client.post('/api/playback',json=cp(v,1500,10,at=now)).json()
    assert stale['stale']
    assert client.get('/api/playback/recent').json()['item']['progress']['position_seconds']==60


def test_no_history_or_resume_from_selection_preview_or_zero_elapsed(client):
    assert client.get('/api/playback/recent').json()['item'] is None
    for body in [cp(video(1),50,0), {**cp(video(1)), 'preview':True}]:
        assert not client.post('/api/playback',json=body).json()['recorded']
    assert client.get('/api/history').json()['total']==0
    assert client.get('/api/playback/recent').json()['item'] is None


def test_finished_clears_resume_does_not_revive_old_unfinished(client):
    now=int(time.time()*1000)
    client.post('/api/playback',json=cp(video(1),300,at=now))
    client.post('/api/playback',json=cp(video(2),1800,ended=True,at=now+1))
    assert client.get('/api/playback/recent').json()['item'] is None
    assert client.get('/api/history?status=completed').json()['total']==1
    assert client.get('/api/history?status=in_progress').json()['total']==1


def test_manual_film_trailer_is_never_a_completed_film(client):
    movie={'url':'film://arrival','title':'Arrival','is_film':True,'film_title':'Arrival',
           'trailer_url':video(2)['url'],'metadata':{'manual_film':True}}
    db.upsert_videos([movie],'candidate',db.now_iso())
    assert client.post('/api/playback',json=cp(movie,120,played=18)).json()['recorded']
    history=client.get('/api/history').json()['items']
    assert len(history)==1 and history[0]['url']==video(2)['url']
    with db.connect() as c:
        row=c.execute('SELECT source,watched_at FROM videos WHERE url=?',(movie['url'],)).fetchone()
    assert row['source']=='candidate' and row['watched_at'] is None
    recent=client.get('/api/playback/recent').json()['item']
    assert recent['url']=='film://arrival' and recent['is_film']
    assert recent['progress']['position_seconds']==120


def test_three_thousand_history_search_pagination_and_truthful_dates(client):
    videos=[video(n, 'Monde étrange et science '+str(n)) for n in range(1,3001)]
    client.post('/api/import/history',json={'items':videos})
    first=client.get('/api/history?limit=30').json()
    assert first['total']==3000 and len(first['items'])==30 and first['has_more']
    assert first['items'][0]['url']==videos[0]['url']
    assert first['items'][0]['date_is_approximate'] and first['items'][0]['progress'] is None
    second=client.get('/api/history?offset=30').json()
    assert not set(v['url'] for v in first['items']) & set(v['url'] for v in second['items'])
    assert client.get('/api/history?q=etrange+science+2999').json()['total']==1
    assert client.get('/api/history?status=in_progress').json()['total']==0
    client.post('/api/playback',json=cp(videos[123],17))
    latest=client.get('/api/history').json()['items'][0]
    assert latest['url']==videos[123]['url'] and not latest['date_is_approximate']
    assert client.get('/api/history?status=imported').json()['total']==2999


def test_personal_search_matches_accent_channel_description_and_not_unrelated(client):
    items=[video(1,'L’épopée de l’espace',channel='Astre'),video(2,'Mon défi',channel='Amixem'),
           video(3,'Un grand récit',metadata={'description':'La création des trous noirs et des étoiles.'}),
           video(4,'Interview espace',channel='LEGEND')]
    client.post('/api/import/candidates',json={'items':items})
    assert client.get('/api/catalog/search?q=epopee+espace').json()['total']==1
    assert client.get('/api/catalog/search?q=astre').json()['items'][0]['channel']=='Astre'
    assert client.get('/api/catalog/search?q=trous+noirs').json()['items'][0]['url']==items[2]['url']
    assert not client.get('/api/catalog/search?q=legend').json()['items']
    assert not client.get('/api/catalog/search?q=notexisting').json()['items']


def test_exact_room_restoration_including_just_watched_selected_item(client):
    items=[video(n) for n in range(1,9)]
    client.post('/api/import/candidates',json={'items':items})
    now=int(time.time()*1000)
    desired={'order_by':'recommended','published_within':0,'mode':'videos','category':'science','duration_filter':'medium','urls':[x['url'] for x in items[::-1]],
             'selected_url':items[3]['url'],'trail':[items[0]['url']],'shuffle_round':3,'client_at':now}
    assert client.post('/api/viewer-state',json=desired).status_code==200
    client.post('/api/playback',json=cp(items[3],300))
    # Server restarts do not regenerate the recommendation list or touch room state.
    db.init_db()
    room=client.get('/api/viewer-state').json()
    assert room['state']=={**desired,'categories':[],'moods':[],'query':'','new_channels_only':False,'request_id':''}
    assert [x['url'] for x in room['items']]==desired['urls']
    assert room['items'][4]['progress']['position_seconds']==300
    old={**desired,'urls':[], 'client_at':now-1000}
    client.post('/api/viewer-state',json=old)
    assert client.get('/api/viewer-state').json()['state']==room['state']


def test_room_restore_applies_new_blocked_channel_without_deleting_history(client):
    items=[video(1,channel='Ego'),video(2,channel='Amixem')]
    client.post('/api/import/candidates',json={'items':items})
    client.post('/api/viewer-state',json={'urls':[x['url'] for x in items],'client_at':int(time.time()*1000)})
    client.post('/api/settings',json={'taste':{'blocked_channels':['Ego']}})
    assert [x['channel'] for x in client.get('/api/viewer-state').json()['items']]==['Amixem']


def test_topic_job_is_distinct_and_returns_only_its_own_results(client):
    one=client.post('/api/discovery/request',json={'query':'trous noirs','mode':'videos'}).json()
    same=client.post('/api/discovery/request',json={'query':'trous noirs','mode':'videos'}).json()
    two=client.post('/api/discovery/request',json={'query':'speedrun','mode':'videos'}).json()
    assert same['request_id']==one['request_id'] and one['request_id']!=two['request_id']
    assert one['jobs']==1 and one['queries'][0]['query']=='trous noirs'
    job=client.get('/api/jobs/next?client_version=0.8.0').json()['job']
    results=[video(1,'Des trous noirs',channel='Astre'),video(2,'Terre plate : preuve'),video(3,'Ma soirée',channel='LEGEND')]
    client.post('/api/jobs/search-result',json={'job_id':job['id'],'items':results})
    returned=client.get('/api/discovery/results/'+one['request_id']).json()
    assert returned['total']==1 and returned['items'][0]['channel']=='Astre'
    assert client.get('/api/discovery/results/'+two['request_id']).json()['items']==[]


def test_shuffle_exclusions_and_filters_never_start_a_job(client):
    items=[video(n, 'Nintendo jeu vidéo '+str(n)) for n in range(1,31)] + [video(33,'Un film — Bande-annonce officielle')]
    client.post('/api/import/candidates',json={'items':items})
    first=client.post('/api/session/generate',json={'category':'gaming'}).json()['items']
    second=client.post('/api/session/generate',json={'category':'gaming','exclude':[x['url'] for x in first],'nonce':'shuffle1'}).json()['items']
    assert first and second and not {x['url'] for x in first} & {x['url'] for x in second}
    assert all('gaming' in x['categories'] and not x['is_film'] for x in second)
    with db.connect() as c:assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


def test_schedule_slots_validation_persistence_and_deduplication(client):
    assert client.post('/api/settings',json={'search_times':['20:15','12:30','20:15']}).json()['search_times']==['12:30','20:15']
    for raw in [['25:00'],['20:70'],['abc'],'20:30',[],[2]]:
        assert client.post('/api/settings',json={'auto_discovery':1,'search_times':raw}).status_code==400
    # A configured slot and a recent occurrence are required. The date includes a timezone.
    occurrence=(datetime.now(timezone.utc)-timedelta(seconds=5)).isoformat()
    body={'occurrence':occurrence,'local_slot':'20:15'}
    one=client.post('/api/schedule/run',json=body).json()
    two=client.post('/api/schedule/run',json=body).json()
    assert one['request_id']==two['request_id']
    assert len(client.get('/api/schedule/status').json()['runs'])==1
    with db.connect() as c:assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==one['jobs']
    client.post('/api/settings',json={'auto_discovery':0})
    assert client.post('/api/schedule/run',json=body).json()['skipped']
    db.init_db();assert client.get('/api/settings').json()['search_times']==['12:30','20:15']


def test_expired_slot_is_not_a_burst_of_historical_searches(client):
    client.post('/api/settings',json={'search_times':['20:15']})
    old=(datetime.now(timezone.utc)-timedelta(hours=5)).isoformat()
    assert client.post('/api/schedule/run',json={'occurrence':old,'local_slot':'20:15'}).json()['skipped']
    client.post('/api/settings',json={'schedule_catch_up':0})
    old=(datetime.now(timezone.utc)-timedelta(minutes=15)).isoformat()
    assert client.post('/api/schedule/run',json={'occurrence':old,'local_slot':'20:15'}).json()['skipped']


def test_migration_snapshot_and_no_reimport_required(client):
    items=[video(n) for n in range(1,3001)]
    client.post('/api/import/history',json={'items':items})
    with db.connect() as c:
        c.execute("DELETE FROM settings WHERE key IN ('_v6_migration','_v8_migration')")
        c.execute("UPDATE settings SET value='5' WHERE key='schema_version'")
        c.execute("DELETE FROM settings WHERE key='search_times'")
        before=[tuple(r) for r in c.execute('SELECT * FROM videos ORDER BY id')]
    db.init_db()
    with db.connect() as c:assert before==[tuple(r) for r in c.execute('SELECT * FROM videos ORDER BY id')]
    assert list((db.DATA_DIR/'backups').glob('before-v8-*.sqlite3'))
    assert client.get('/api/diagnostics').json()['history']==3000
