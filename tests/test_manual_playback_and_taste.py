import json
from server import db, main
from server.preferences import apply_personal_defaults, excluded_by_taste
from server.recommender import build_profile, make_session
from conftest import video


def test_manual_defaults_and_explicit_preferences(client):
    settings = client.get('/api/settings').json()
    assert settings['preview_enabled'] == '0'
    assert settings['playback_mode'] == 'explicit_click'
    assert settings['taste']['liked_channels'] == ['Ego', 'Amixem', 'Astre']
    assert settings['taste']['blocked_channels'] == ['LEGEND']
    assert settings['taste']['avoid_conspiracy'] is True


def test_old_client_cannot_turn_autoplay_back_on(client):
    for value in [1, True, '1', 'true']:
        result = client.post('/api/settings', json={'preview_enabled': value}).json()
        assert result['preview_enabled'] == '0'
        assert db.get_settings()['preview_enabled'] == '0'


def test_v51_migration_retains_history_feedback_and_merges_taste():
    entries = [video(n, channel='Ma chaîne') for n in range(1, 101)]
    db.upsert_videos(entries, 'history', db.now_iso())
    with db.connect() as conn:
        conn.execute("DELETE FROM settings WHERE key='_personal_taste_v51'")
        conn.execute("UPDATE settings SET value='1' WHERE key='preview_enabled'")
        conn.execute("UPDATE settings SET value=? WHERE key='taste'", (json.dumps({'liked_channels': ['Ancien favori', 'LEGEND'], 'blocked_channels': ['Amixem', 'Autre chaîne'], 'blocked_topics': ['football']}),))
        conn.execute('INSERT INTO feedback(video_url,action,created_at) VALUES(?,?,?)', (entries[0]['url'], 'like', db.now_iso()))
        before = [tuple(r) for r in conn.execute('SELECT * FROM videos ORDER BY id')]
        feedback = [tuple(r) for r in conn.execute('SELECT * FROM feedback')]
    db.init_db()
    with db.connect() as conn:
        assert before == [tuple(r) for r in conn.execute('SELECT * FROM videos ORDER BY id')]
        assert feedback == [tuple(r) for r in conn.execute('SELECT * FROM feedback')]
    assert db.get_settings()['preview_enabled'] == '0'
    taste = json.loads(db.get_settings()['taste'])
    assert taste['liked_channels'] == ['Ancien favori', 'Ego', 'Amixem', 'Astre']
    assert taste['blocked_channels'] == ['Autre chaîne', 'LEGEND']
    assert taste['blocked_topics'] == ['football']
    assert list((db.DATA_DIR/'backups').glob('before-v5.1-*.sqlite3'))


def test_subsequent_boot_does_not_overwrite_user_edits(client):
    changed = {'liked_channels': ['Mon autre favori'], 'blocked_channels': [], 'avoid_conspiracy': False}
    client.post('/api/settings', json={'taste': changed})
    db.init_db()
    result = client.get('/api/settings').json()['taste']
    assert result['liked_channels'] == changed['liked_channels']
    assert result['blocked_channels'] == []
    assert result['avoid_conspiracy'] is False


def test_discovery_uses_topics_instead_of_explicit_favourite_feeds(client):
    result = client.post('/api/discovery/request', json={'mode': 'videos', 'category': 'all'}).json()
    queries = [q['query'] for q in result['queries']]
    assert all(not any(name.casefold() in q.casefold() for name in ["Ego", "Amixem", "Astre"]) for q in queries)
    assert not any('legend' in q.lower() for q in queries)


def test_legend_filtered_not_legend_of_zelda():
    taste = apply_personal_defaults({})
    content = [video(1, 'Une histoire', channel='@LEGEND'), video(2, 'The Legend of Zelda', channel='Nintendo'), video(3, 'Notre défi', channel='Amixem')]
    selected, _ = make_session(content, [], [], taste=taste)
    assert {x['url'] for x in selected} == {content[1]['url'], content[2]['url']}


def test_excluded_history_never_drives_recommendation_profile():
    taste = apply_personal_defaults({})
    history = [video(n, 'Des expériences mystérieuses', channel='LEGEND') for n in range(1, 15)]
    history += [video(20, 'La Terre est plate, la preuve', channel='Chaîne test')]
    profile = build_profile(history, [], [], taste)
    assert profile['history_count'] == 15  # Retain storage and truthful count.
    assert profile['usable_history_count'] == 0
    assert 'legend' not in profile['channels']
    assert 'mystery' not in profile['categories']
    assert not profile['tokens']


def test_filter_is_switchable_and_critical_science_not_blanket_blocked():
    doubtful = video(1, 'La Terre est plate : la preuve')
    critical = video(2, 'Terre plate : debunk scientifique')
    science = video(3, 'Les trous noirs et le mystère de la gravité')
    for item in [critical, science]:
        assert not excluded_by_taste(item, {'avoid_conspiracy': True})
    assert excluded_by_taste(doubtful, {'avoid_conspiracy': True})
    assert not excluded_by_taste(doubtful, {'avoid_conspiracy': False})


def test_keywords_help_filter_but_fiction_is_not_classified_as_conspiracy():
    item = video(1, 'Nos révélations du soir', metadata={'keywords': ['chemtrails']})
    assert excluded_by_taste(item, {'avoid_conspiracy': True})
    fiction = video(2, 'Terre plate — film bande-annonce officielle')
    assert not excluded_by_taste(fiction, {'avoid_conspiracy': True})


def test_preference_channel_name_matches_without_substrings():
    content = [video(1, 'Un nouveau défi', channel='@Ego'), video(2, 'Un nouveau défi', channel='Lego')]
    selected, _ = make_session(content, [], [], taste={'liked_channels': ['Ego']}, exploration=0)
    assert next(v for v in selected if v['channel']=='@Ego')['reason']=='Une chaîne que tu as choisie dans tes goûts.'
    assert next(v for v in selected if v['channel']=='Lego')['reason']!='Une chaîne que tu as choisie dans tes goûts.'
