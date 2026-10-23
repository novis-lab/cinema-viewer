import json,sqlite3,time
from datetime import datetime,timezone,timedelta
from server import db,main
from conftest import video

def read_all():
    with db.connect() as c:return db.rows_to_dict(c.execute('SELECT * FROM videos'))

def test_three_thousand_cap_and_reimport_keeps_actual_watches(client):
    vids=[video(n) for n in range(1,3102)]
    start=time.perf_counter();r=client.post('/api/import/history',json={'items':vids}).json()
    assert r['imported']==3000;assert len(read_all())==3000
    actual=video(4999,watched_seconds=90,total_seconds=1800)
    assert client.post('/api/watch',json=actual).json()['recorded']
    r=client.post('/api/import/history',json={'items':vids[:850]}).json()
    assert r['total_history']==851
    assert any(v['youtube_id']==actual['youtube_id'] and v['watched_at'] for v in read_all())
    assert time.perf_counter()-start<20

def test_no_history_from_preview_or_scrape(client):
    v=video(1,watched_seconds=50,preview=True)
    assert not client.post('/api/watch',json=v).json()['recorded'];assert not read_all()
    for value in [None,0,'bad',9]:
        v['preview']=False;v['watched_seconds']=value
        assert not client.post('/api/watch',json=v).json()['recorded']
    client.post('/api/import/candidates',json={'items':[v]})
    assert read_all()[0]['source']=='candidate';assert read_all()[0]['watched_at'] is None

def test_metadata_repair_preserves_watch_time_and_rank():
    v=video(1,'50:31 En cours de lecture',watched_at='2026-08-01T12:30:00+00:00',watched_seconds=80,metadata={'history_rank':50,'approximate_date':True})
    db.upsert_videos([v],'history','2026-09-01T00:00:00+00:00')
    db.upsert_videos([video(1,'Le vrai documentaire')],'candidate',db.now_iso(),metadata_only=True)
    x=read_all()[0];assert x['title']=='Le vrai documentaire';assert x['watched_at']==v['watched_at'];assert x['metadata']['history_rank']==50;assert x['source']=='history'
    assert x['last_seen']=='2026-09-01T00:00:00+00:00'
    db.upsert_videos([video(1,'23:06')],'candidate',db.now_iso());assert read_all()[0]['title']=='Le vrai documentaire'

def test_migration_canonical_dedup_backup_feedback():
    now=db.now_iso();db.upsert_videos([video(1,'Un vrai titre')],'candidate',now)
    with db.connect() as c:
        c.execute("UPDATE videos SET url=url||'&pp=tracked',title='50:31 En cours de lecture'")
        c.execute("INSERT INTO feedback(video_url,action,created_at) SELECT url,'love',? FROM videos",(now,))
        c.execute("INSERT INTO videos(youtube_id,url,title,channel,source,first_seen,last_seen,watched_at,watched_seconds) VALUES(?,?,?,?,?,?,?,?,?)",('test0000001','https://youtu.be/test0000001','Vrai titre réparé','Ma chaîne','history',now,now,now,150))
        c.execute("DELETE FROM settings WHERE key='schema_version'")
    db.init_db();rows=read_all();assert len(rows)==1
    assert rows[0]['title']=='Vrai titre réparé';assert rows[0]['source']=='history';assert rows[0]['watched_seconds']==150
    assert rows[0]['url']=='https://www.youtube.com/watch?v=test0000001'
    with db.connect() as c:assert c.execute('SELECT video_url FROM feedback').fetchone()[0]==rows[0]['url']
    assert list((db.DATA_DIR/'backups').glob('before-v5-*.sqlite3'))

def test_fresh_session_after_feedback_and_correction(client):
    client.post('/api/import/candidates',json={'items':[video(1,'Une enquête scientifique'),video(2,'Nintendo gameplay')]})
    r=client.post('/api/session/generate',json={'category':'gaming'}).json();assert len(r['items'])==1
    v=r['items'][0];client.post('/api/feedback',json={'url':v['url'],'action':'dislike'})
    assert not client.post('/api/session/generate',json={'category':'gaming'}).json()['items']
    client.post('/api/videos/correct',json={'url':video(1)['url'],'categories':['gaming'],'format':'documentary','content_type':'video'})
    assert len(client.post('/api/session/generate',json={'category':'gaming'}).json()['items'])==1

def test_queries_no_film_pollution_and_old_extension_gated(client):
    r=client.post('/api/discovery/request',json={'mode':'videos','category':'gaming'}).json()
    assert r['queries'];assert all(q['kind']=='video' and 'bande annonce' not in q['query'] for q in r['queries'])
    assert client.get('/api/jobs/next?client_version=0.4.0').json()['upgrade_required']
    j=client.get('/api/jobs/next?client_version=0.8.0').json()['job'];assert j['kind']=='youtube_search'
    client.post('/api/jobs/cancel',json={'request_id':r['request_id']})
    x=client.post('/api/jobs/search-result',json={'job_id':j['id'],'items':[video(1)]}).json();assert x['ignored'];assert not read_all()

def test_repair_jobs_partial_and_stoppable(client):
    client.post('/api/import/candidates',json={'items':[video(n,'23:06') for n in range(1,31)]})
    r=client.post('/api/repair/request',json={'limit':30}).json();assert r['jobs']==3
    j=client.get('/api/jobs/next?client_version=0.8.0').json()['job']
    ids=j['payload']['ids'];items=[{'youtube_id':id,'title':'Titre réparé'} for id in ids]
    assert client.post('/api/jobs/metadata-result',json={'job_id':j['id'],'items':items}).json()['repaired']==12
    client.post('/api/jobs/cancel',json={'request_id':r['request_id']})
    d=client.get('/api/diagnostics').json();assert d['missing_titles']==18;assert d['history']==0

def test_job_timeout_retried_then_failed(client):
    r=client.post('/api/discovery/request',json={'category':'travel'}).json()
    j=client.get('/api/jobs/next?client_version=0.8.0').json()['job'];old=(datetime.now(timezone.utc)-timedelta(minutes=8)).isoformat()
    for turn in range(2):
        with db.connect() as c:c.execute("UPDATE jobs SET status='working',updated_at=? WHERE id=?",(old,j['id']))
        result=client.get('/api/jobs/next?client_version=0.8.0').json()
        if turn==0:assert result['job']['id']==j['id']
    assert client.get('/api/jobs/'+str(j['id'])).json()['status']=='failed'

def test_manual_film_no_full_playback_and_trailer_job(client):
    client.post('/api/import/candidates',json={'items':[video(1,'Un thriller film complet')]})
    r=client.post('/api/session/generate',json={'mode':'films'}).json();assert r['items'][0]['trailer_url']==''
    assert client.get('/api/jobs/next?client_version=0.8.0').json()['job']['kind']=='trailer_search'

def test_local_origin_guard_and_validation(client):
    assert client.post('/api/settings',json={},headers={'Origin':'https://evil.example'}).status_code==403
    assert client.post('/api/settings',data='x').status_code==415
    assert client.post('/api/settings',json={'taste':'bad'}).status_code==400
    assert client.post('/api/session/generate',json={'category':'not_a_filter'}).status_code==400
    assert client.get('/api/bootstrap').json()['health']['version']=='0.8.0'
    assert client.get('/manifest.webmanifest').json()['id']=='/'
