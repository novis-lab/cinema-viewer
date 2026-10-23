from datetime import datetime,timezone
from server.recommender import make_session,build_profile,feedback_state
from conftest import video

def fb(v,action):return {'video_url':v['url'],'action':action,'created_at':datetime.now(timezone.utc).isoformat()}
def titles(cands,**kw):return [x['title'] for x in make_session(cands,[],[],**kw)[0]]

def test_strict_filters_never_fall_back_to_other_topics():
    c=[video(1,'Histoire et documentaire'),video(2,'Gameplay Nintendo'),video(3,'Thriller film bande-annonce'),video(4,'Le python informatique')]
    assert titles(c,category='gaming')==['Gameplay Nintendo']
    assert titles(c,category='science')==['Le python informatique']
    assert titles(c,category='documentary')==['Histoire et documentaire']
    assert titles(c,category='music')==[]
    assert titles(c,mode='films')==['Thriller film bande-annonce']
    assert 'Thriller film bande-annonce' not in titles(c)

def test_duration_unknown_not_assigned_false_duration():
    c=[video(1,duration=500),video(2,duration=2400),video(3,duration=4500),video(4,duration=None)]
    for key,n in [('short',1),('medium',2),('long',3)]:
        out,_=make_session(c,[],[],duration_filter=key);assert len(out)==1;assert out[0]['url']==c[n-1]['url']

def test_seen_bad_title_and_dislike_excluded():
    c=[video(1),video(2),video(3,'23:06'),video(4)]
    out,_=make_session(c,[c[0]],[fb(c[1],'dislike'),fb(c[3],'seen')]);assert not out

def test_pas_ce_soir_does_not_change_taste():
    v=video(1);a=build_profile([],[],[v]);b=build_profile([],[fb(v,'not_today')],[v]);
    assert a['categories']==b['categories'];assert a['channels']==b['channels'];assert a['tokens']==b['tokens']
    assert make_session([v],[],[fb(v,'not_today')])[0]==[]

def test_saved_not_rating_not_limited_to_two_per_channel():
    c=[video(n,channel='Ma chaîne') for n in range(1,20)]
    feedback=[fb(v,'save') for v in c];feedback+=[fb(c[0],'love')]
    st=feedback_state(feedback);assert st[c[0]['url']]['saved'];assert st[c[0]['url']]['rating']=='love'
    out,_=make_session(c,[],feedback,mode='saved');assert len(out)==19

def test_candidate_feedback_trains_topics_even_without_watch():
    v=video(1,'Un voyage au cœur des galaxies');p=build_profile([],[fb(v,'love')],[v]);assert p['categories']['science']>0;assert p['channels']

def test_user_exclusions_strict_and_boundary_based():
    c=[video(1,'Ma vie quotidienne',channel='Non'),video(2,'IA et bureautique'),video(3,'Un mariage')]
    out,_=make_session(c,[],[],taste={'blocked_channels':['Non'],'blocked_topics':['IA']})
    assert [x['url'] for x in out]==[c[2]['url']]

def test_channel_learning_requires_consistency():
    h=[video(n,'Découvrir les jeux vidéo',channel='Gaming pur') for n in range(1,6)]
    c=video(50,'Une belle surprise',channel='Gaming pur')
    assert make_session([c],h,[],category='gaming')[0]
    assert not make_session([c],h[:2],[],category='gaming')[0]

def test_no_fake_confidence_and_one_per_channel_diversity():
    c=[video(n,channel='La chaîne') for n in range(1,10)]
    out,_=make_session(c,[],[]);assert len(out)==1;assert all('confidence' not in x for x in out)
