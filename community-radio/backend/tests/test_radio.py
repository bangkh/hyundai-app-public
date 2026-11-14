import copy
import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.models import Profile, Axes
from app.policy import eligible, inspect, digest
from app.service import Radio
from app.store import Store

DATA=json.loads((Path(__file__).parents[1]/'fixtures/posts.json').read_text(encoding='utf-8'))
@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path/'test.sqlite3'))
@pytest.fixture
def radio(client): return client.app.state.radio
@pytest.mark.parametrize('post',DATA,ids=[p['id'] for p in DATA])
def test_120_annotated_samples(post,radio):
    result=radio.classifier.analyze(post)
    assert result['safety_status']==post['expected_status']
    assert result['severity']==post['expected_severity']
@pytest.mark.parametrize('text',['연락처 010-1234-5678','문의 abc@example.com','미성년자 성착취','비동의 성적','살해 협박','혐오 선동','불법행위 조장'])
def test_risk_independent_of_level(text,radio):
    post={**radio.posts[0],'body':text,**inspect(text)}
    for level in range(5): assert eligible(post,Profile(level=level,axes=Axes(profanity=4,sexual=4,violence=4,dark_humor=4))) is None
@pytest.mark.parametrize('rights',['unverified','prohibited'])
def test_rights_never_bypassed(rights,radio):
    p={**radio.posts[0],'rights_status':rights}
    for level in range(5): assert eligible(p,Profile(level=level)) is None

def test_profanity_softening(radio):
    p=copy.deepcopy(radio.posts[0]);p['body']='씨발, 버스를 놓쳤지만 다음 버스를 탔다.';p.update(inspect(p['body']))
    assert '씨발' not in eligible(p,Profile(level=0))

def test_radio_body_never_carries_the_soften_marker(radio):
    # 라디오는 본문을 소리 내어 읽는다. [순화]는 화면용 표시라 남기지 않고, 감탄사는 '이런'으로 읽는다.
    p=copy.deepcopy(radio.posts[0]);p['body']='젠장, 그래도 웃고 넘겼다.';p.update(inspect(p['body']))
    assert eligible(p,Profile(level=0,axes=Axes(profanity=0)))=='이런, 그래도 웃고 넘겼다.'

def test_radio_leaves_out_posts_that_cannot_be_read_cleanly(radio):
    # 문장 가운데 욕설은 지우면 문장이 깨지므로 라디오 목록에서 뺀다.
    p=copy.deepcopy(radio.posts[0]);p['body']='그 개새끼가 오늘도 늦었다.';p.update(inspect(p['body']))
    assert eligible(p,Profile(level=0,axes=Axes(profanity=0))) is None

def test_no_radio_post_contains_the_soften_marker(client):
    for level in range(3):
        profile=client.get('/api/profile').json();profile.update(level=level,axes={**profile['axes'],'profanity':0})
        assert client.patch('/api/profile',json=profile).status_code==200
        items=client.get('/api/posts',params={'offset':0,'limit':150}).json()['items']
        assert items and all('[순화]' not in p['body'] for p in items)
def test_unseen_text_review(radio):
    assert radio.classifier.analyze({'title':'새로운 글','body':'아무 문제도 없어 보이는 문장'})['safety_status']=='review'
def test_api_failure_closed(radio):
    class Broken:
        def analyze(self,p): raise TimeoutError()
    radio.classifier=Broken();radio.reload();assert radio.candidates()==[]
def test_low_confidence_and_audio_unsuitable(radio):
    p=copy.deepcopy(radio.posts[0]);p['classification_confidence']=.2
    assert eligible(p,Profile()) is None
    p['classification_confidence']=.9;p['audio_suitability']=20
    assert eligible(p,Profile()) is None

def test_profile_validation_persistence(client,tmp_path):
    p=client.get('/api/profile').json();p.update(interests=['게임'],level=2)
    assert client.patch('/api/profile',json=p).status_code==200
    assert client.get('/api/profile').json()==p
    assert Radio(Store(client.app.state.radio.store.path)).profile().level==2
    p['level']=4;assert client.patch('/api/profile',json=p).status_code==422
    p['level']=1;p['axes']['sexual']=-1;assert client.patch('/api/profile',json=p).status_code==422
@pytest.mark.parametrize('minutes',[5,10,20])
def test_duration_and_unique_session(minutes,client):
    s=client.post('/api/radio/sessions',json={'minutes':minutes}).json()
    assert len(s['queue'])==len(set(s['queue']))
    assert minutes*60<=s['estimated_seconds']<=minutes*60+150
    bodies=[digest(e['body']) for e in s['episodes']];assert len(bodies)==len(set(bodies))
def test_duplicate_and_near_duplicate(radio):
    p=copy.deepcopy(radio.posts[0]);p['id']='duplicate';radio.posts.append(p)
    q=copy.deepcopy(p);q['id']='near';q['body']+=' 정말.';radio.posts.append(q)
    candidates=radio.candidates(False)
    assert sum(p['duplicate_cluster_id']==DATA[0]['duplicate_cluster_id'] for p in candidates)==1
    assert len({p['duplicate_cluster_id'] for p in candidates})==len(candidates)

def test_interest_and_feedback_change_ranking(client,radio):
    p=client.get('/api/profile').json();p['interests']=['게임'];client.patch('/api/profile',json=p)
    first=radio.candidates(False);assert first[0]['tags']==['게임']
    id=next(p['id'] for p in first if p['tags']==['IT']);before=next(p['score'] for p in first if p['id']==id)
    client.post('/api/feedback',json={'post_id':id,'action':'like'})
    assert next(p['score'] for p in radio.candidates(False) if p['id']==id)>before
    assert radio.profile().level==1
    client.post('/api/feedback',json={'post_id':id,'action':'dislike'})
    assert next(p['score'] for p in radio.candidates(False) if p['id']==id)<before
    client.post('/api/feedback',json={'post_id':id,'action':'skip'})
    assert id not in [p['id'] for p in radio.candidates()]

def test_downshift_revalidates_and_direct_script_is_protected(client,radio):
    p=client.get('/api/profile').json();p.update(level=2,axes={'profanity':4,'sexual':2,'violence':2,'dark_humor':2});client.patch('/api/profile',json=p)
    s=client.post('/api/radio/sessions',json={'minutes':0}).json()
    adult=next(p for p in s['episodes'] if p['severity']['sexual']==2)
    assert client.post(f"/api/radio/episodes/{adult['id']}/audio",json={}).status_code==200
    p['level']=0;client.patch('/api/profile',json=p)
    updated=client.get('/api/radio/current').json()
    assert adult['id'] not in updated['queue']
    assert client.post(f"/api/radio/episodes/{adult['id']}/script").status_code==403
    assert client.post(f"/api/radio/episodes/{adult['id']}/audio",json={}).status_code==403

def test_final_script_is_rechecked(client,radio):
    class BadDJ:
        def generate(self,*args): return '연락처 010-1234-5678'
    radio.dj=BadDJ()
    assert client.post('/api/radio/episodes/demo-001/script').status_code==403

def test_admin_revocation_and_report(client,monkeypatch):
    assert client.delete('/api/posts/demo-001').status_code==403
    monkeypatch.setenv('RADIO_ADMIN_TOKEN','test-token')
    assert client.delete('/api/posts/demo-001',headers={'X-Admin-Token':'test-token'}).status_code==200
    assert client.post('/api/radio/episodes/demo-001/script').status_code==403
    radio=client.app.state.radio
    restarted=Radio(Store(radio.store.path));assert restarted.posts[0]['body']==''
    client.post('/api/feedback',json={'post_id':'demo-006','action':'report'})
    assert client.post('/api/radio/episodes/demo-006/script').status_code==403

def test_history_deletion_and_resume(client):
    s=client.post('/api/radio/sessions',json={'minutes':5}).json();id=s['queue'][0]
    assert client.patch('/api/radio/sessions/'+s['id'],json={'post_id':id,'char_index':30}).status_code==200
    assert client.get('/api/radio/current').json()['char_index']==30
    client.post('/api/feedback',json={'post_id':id,'action':'complete'})
    assert client.delete('/api/profile/history').status_code==200
    assert client.get('/api/radio/current').json() is None
    assert client.app.state.radio.store.get('feedback',[])==[]

def test_origin_and_host_guards(client):
    assert client.get('/api/profile',headers={'Origin':'https://evil.test'}).status_code==403
    assert client.get('/api/profile',headers={'Host':'evil.test'}).status_code==403

def test_audio_metadata(client):
    a=client.post('/api/radio/episodes/demo-001/audio',json={'speed':1}).json()
    assert a['mode']=='browser_speech' and a['audio_url'] is None and a['duration_is_estimate']
    assert client.post('/api/radio/episodes/demo-001/audio',json={'speed':10}).status_code==422

def test_recent_rating_cannot_be_spammed(client,radio):
    for _ in range(5):client.post('/api/feedback',json={'post_id':'demo-001','action':'like'})
    assert len(radio.store.get('feedback'))==1


def test_spoken_softening_changes_only_standalone_interjections():
    from app.profanity import soften_for_speech
    assert soften_for_speech('젠장, 버스를 놓쳤다.', 0) == '이런, 버스를 놓쳤다.'
    assert soften_for_speech('아침이었다. 씨발, 또 늦었다.', 0) == '아침이었다. 이런, 또 늦었다.'
    assert soften_for_speech('그는 씨발이라고 말했다.', 0) is None
    assert soften_for_speech('친구가 씨발, 이라고 했다.', 0) is None
    assert soften_for_speech('그 씨발놈이 왔다.', 0) is None
