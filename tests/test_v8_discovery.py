"""V8 regressions: deliberate discovery, preserved data, no fake novelty."""
import json
import time
from datetime import datetime, timezone
import pytest
from conftest import video
from server import db
from server.discovery import Intent, plan_queries, validate_intent


def claim(client):
    return client.get('/api/jobs/next?client_version=0.8.0').json()['job']


def finish(client, job, items):
    r=client.post('/api/jobs/search-result',json={'job_id':job['id'],'items':items})
    assert r.status_code==200, r.text
    return r.json()


def test_default_plan_varies_topics_not_favourite_channels():
    profile={'taste':{'liked_channels':['Ego','Amixem','Astre']},'categories':{'gaming':20},'channels':{'ego':9}}
    a=plan_queries(profile,Intent(),1);b=plan_queries(profile,Intent(),2)
    assert len(a)==6 and a!=b
    assert len({x['category'] for x in a})>=4
    assert all(not any(name in q['query'].lower() for name in ['ego','amixem','astre','legend']) for q in a+b)


def test_multi_category_round_robin_and_literal_query():
    plan=plan_queries({},Intent(categories=['science','gaming','entertainment'],moods=['learn','relax'],query='Les océans inconnus'),2)
    assert plan[0]['query']=='Les océans inconnus'
    assert len(plan)<=6
    assert {'science','gaming','entertainment'}<={q['category'] for q in plan}
    assert all('Les océans inconnus' in q['query'] for q in plan)
    assert len(plan_queries({},Intent(query='Les océans inconnus'),0))==1


@pytest.mark.parametrize('body',[{'categories':['invented']},{'categories':['all']},{'moods':['invented']},{'categories':['science']*7},{'moods':['learn']*4},{'query':'a'*201}])
def test_intent_validation(client,body):
    assert client.post('/api/discovery/request',json=body).status_code in (400,422)


def test_no_favourite_feed_jobs_and_persisted_rotation(client):
    a=client.post('/api/discovery/request',json={'categories':['gaming','science']}).json()
    assert 2<=a['jobs']<=6
    queries_a=[q['query'] for q in a['queries']]
    for _ in range(a['jobs']):
        job=claim(client);assert job['kind']=='youtube_search'
        assert job['payload']['diverse_results'] and job['payload']['limit']==24
        finish(client,job,[])
    db.init_db()
    b=client.post('/api/discovery/request',json={'categories':['gaming','science']}).json()
    assert b['request_id']!=a['request_id']
    assert [q['query'] for q in b['queries']]!=queries_a
    assert client.get('/api/settings').json()['discovery_intent']['categories']==['gaming','science']


def test_exact_topic_search_does_not_overwrite_evening_intent(client):
    client.post('/api/settings',json={'discovery_intent':{'categories':['gaming'],'moods':['laugh']}})
    client.post('/api/discovery/request',json={'query':'comment fabriquer une lampe','persist_intent':False})
    assert client.get('/api/settings').json()['discovery_intent']['categories']==['gaming']


def test_multiselect_is_union_and_one_per_channel(client):
    items=[video(1,'Documentaire science physique'), video(2,'Jeu vidéo speedrun record'),video(3,'Cuisine recette gâteau'),video(4,'Documentaire physique étoiles',channel='Chaîne 1')]
    client.post('/api/import/candidates',json={'items':items})
    r=client.post('/api/session/generate',json={'categories':['science','gaming']}).json()['items']
    assert len(r)==2 and len({x['channel'] for x in r})==2
    assert any('gaming' in x['categories'] for x in r)
    assert any('science' in x['categories'] for x in r)
    assert not any(x['url']==items[2]['url'] for x in r)


def test_new_channels_excludes_history_and_favourites_not_just_favourite_feeds(client):
    client.post('/api/import/history',json={'items':[video(100,channel='Déjà découverte')]})
    items=[video(1,channel='Déjà découverte'),video(2,channel='Ego'),video(3,channel='Nouvelle piste')]
    client.post('/api/import/candidates',json={'items':items})
    r=client.post('/api/session/generate',json={'new_channels_only':True}).json()['items']
    assert [x['channel'] for x in r]==['Nouvelle piste']


def test_collector_counts_unique_new_and_filters_unwanted_content(client):
    existing=video(1,channel='Même chaîne')
    history=video(99,channel='Déjà vue')
    client.post('/api/import/candidates',json={'items':[existing]})
    client.post('/api/import/history',json={'items':[history]})
    req=client.post('/api/discovery/request',json={'query':'science'}).json()
    items=[existing,existing,history]+[video(n,channel='Même chaîne') for n in range(2,9)]
    items += [video(20,channel='LEGEND'),video(21,'La Terre est plate : la preuve'),video(22,'Film : bande annonce officielle'),video(23,'En cours de lecture'),video(24,channel='Autre chaîne')]
    finish(client,claim(client),items)
    s=client.get('/api/discovery/status/'+req['request_id']).json()
    assert s['finished'] and s['retained']==5 and s['new']==4 and s['channels']==2
    assert s['filtered']>=6
    r=client.post('/api/session/generate',json={'request_id':req['request_id']}).json()['items']
    assert len(r)==2
    req2=client.post('/api/discovery/request',json={'query':'science'}).json()
    finish(client,claim(client),[existing,video(24,channel='Autre chaîne')])
    s2=client.get('/api/discovery/status/'+req2['request_id']).json()
    assert s2['retained']==2 and s2['new']==0


def test_request_provenance_scopes_selection_and_does_not_fabricate_category(client):
    client.post('/api/import/candidates',json={'items':[video(500,'La science des étoiles',channel='Astre')]})
    req=client.post('/api/discovery/request',json={'categories':['gaming'],'query':'speedrun'}).json()
    finish(client,claim(client),[video(1,'Speedrun jeu vidéo découverte'),video(2,'Recette de cuisine gâteau')])
    r=client.post('/api/session/generate',json={'request_id':req['request_id'],'categories':['gaming'],'query':'speedrun'}).json()['items']
    assert len(r)==1 and r[0]['url']==video(1)['url']
    with db.connect() as c:
        cooking=dict(c.execute('SELECT * FROM videos WHERE url=?',(video(2)['url'],)).fetchone())
    assert 'gaming' not in json.loads(cooking['metadata_json']).get('manual_categories',[])


def test_seen_is_visible_in_history_without_fabricated_playback(client):
    v=video(1);client.post('/api/import/candidates',json={'items':[v]})
    client.post('/api/feedback',json={'url':v['url'],'action':'seen'})
    r=client.get('/api/history').json()['items']
    assert len(r)==1 and r[0]['seen'] and r[0]['progress'] is None
    assert not client.post('/api/session/generate',json={}).json()['items']
    client.post('/api/feedback',json={'url':v['url'],'action':'unseen'})
    assert client.post('/api/session/generate',json={}).json()['items']


def test_shuffle_exhaustion_does_not_create_searches(client):
    client.post('/api/import/candidates',json={'items':[video(1),video(2)]})
    first=client.post('/api/session/generate',json={}).json()['items']
    r=client.post('/api/session/generate',json={'exclude':[v['url'] for v in first],'nonce':'another'}).json()
    assert r['items']==[] and r['exhausted']
    with db.connect() as c:assert c.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


def test_schedule_uses_multiselect_intent_without_overwriting_it(client):
    intent={'categories':['science','gaming'],'moods':['learn'],'query':'aventure','new_channels_only':True}
    client.post('/api/settings',json={'auto_discovery':1,'search_times':['18:30'],'discovery_intent':intent})
    r=client.post('/api/schedule/run',json={'occurrence':datetime.now(timezone.utc).isoformat(),'local_slot':'18:30'}).json()
    assert r['jobs']>0
    job=claim(client)['payload']
    assert job['categories']==intent['categories'] and job['new_channels_only']
    assert 'aventure' in job['query']


def test_cancel_keeps_partial_results_and_rejects_late_batch(client):
    req=client.post('/api/discovery/request',json={'categories':['science']}).json()
    finish(client,claim(client),[video(1)])
    late=claim(client)
    client.post('/api/jobs/cancel',json={'request_id':req['request_id']})
    finish(client,late,[video(2)])
    s=client.get('/api/discovery/status/'+req['request_id']).json()
    assert s['finished'] and s['retained']==1
    assert client.get('/api/discovery/results/'+req['request_id']).json()['total']==1


def test_room_multiselect_and_request_scope_survive_restart(client):
    body={'categories':['science','gaming'],'moods':['learn','relax'],'query':'une aventure','new_channels_only':True,'request_id':'1234abcd','client_at':int(time.time()*1000)}
    assert client.post('/api/viewer-state',json=body).status_code==200
    db.init_db();r=client.get('/api/viewer-state').json()['state']
    for k,v in body.items():assert r[k]==v


def test_latest_background_search_has_original_intent_and_status(client):
    assert client.get('/api/discovery/latest').json()['request_id']==''
    body={'categories':['science','gaming'],'moods':['learn'],'order_by':'recommended'}
    req=client.post('/api/discovery/request',json=body).json()
    for _ in range(req['jobs']):finish(client,claim(client),[video(1)])
    latest=client.get('/api/discovery/latest').json()
    assert latest['request_id']==req['request_id'] and latest['finished'] and latest['retained']==1
    assert latest['intent']['order_by']=='recommended'
    assert latest['intent']['categories']==body['categories'] and latest['created_at']


def test_v8_migration_cancels_only_old_discovery_jobs_and_preserves_data(client):
    from server.main import insert_job
    client.post('/api/import/history',json={'items':[video(n) for n in range(1,3001)]})
    client.post('/api/settings',json={'search_times':['18:30','22:00']})
    client.post('/api/feedback',json={'url':video(7)['url'],'action':'like'})
    with db.connect() as c:
        c.execute("DELETE FROM settings WHERE key='_v8_migration'")
        search=insert_job(c,'youtube_search',{'query':'Ego','request_id':'oldfeed'})
        repair=insert_job(c,'metadata_repair',{'ids':['test0000007'],'request_id':'repair'})
        before=[tuple(x) for x in c.execute('SELECT * FROM videos ORDER BY id')]
    db.init_db()
    with db.connect() as c:
        assert before==[tuple(x) for x in c.execute('SELECT * FROM videos ORDER BY id')]
        assert c.execute('SELECT status FROM jobs WHERE id=?',(search,)).fetchone()[0]=='cancelled'
        assert c.execute('SELECT status FROM jobs WHERE id=?',(repair,)).fetchone()[0]=='pending'
        assert c.execute("SELECT count(*) FROM feedback WHERE action='like'").fetchone()[0]==1
    assert client.get('/api/settings').json()['search_times']==['18:30','22:00']
    assert list((db.DATA_DIR/'backups').glob('before-v8-*.sqlite3'))


def test_http_origin_and_current_manifest_assets_are_served(client):
    from pathlib import Path
    import re
    response=client.get('/')
    assert response.headers['referrer-policy']=='strict-origin-when-cross-origin'
    for asset in re.findall(r'(?:src|href)="(/assets/[^\"]+)"',response.text):
        assert client.get(asset).status_code==200,asset
    root=Path(__file__).resolve().parents[1]
    source=(root/'web/assets/player.js').read_text()
    assert 'origin:location.origin' in source and "frame.referrerPolicy='strict-origin-when-cross-origin'" in source
    assert 'documentPictureInPicture' not in (root/'web/assets/floating.js').read_text()
    sw=(root/'web/sw.js').read_text()
    for asset in re.findall(r"'(/[^']+)'",sw.split('self.addEventListener')[0]):
        assert client.get(asset).status_code==200,asset


def test_broad_youtube_entertainment_category_reclassifies_old_cached_metadata():
    from server.recommender import item_info
    v=video(1,'On est allés au bout',metadata={'youtube_category':'Entertainment'})
    v['metadata']['classification']={'version':5,'categories':[]}
    info=item_info(v)
    assert 'entertainment' in info['categories'] and info['version']==8
