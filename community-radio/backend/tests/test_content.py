import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.policy import inspect, eligible
from app.models import Profile
from app.profanity import soften

@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path/'content.sqlite3'))

@pytest.mark.parametrize('word',['씨발','씨.발','씨 발','씨\u200b발','ㅅㅂ','ㅅ.ㅂ','ㅈㄴ','개새끼','존나','시벌'])
def test_obfuscated_profanity(word):
    assert inspect(word)['severity']['profanity'] >= 3
    clean=soften(word,0)
    assert inspect(clean)['severity']['profanity']==0

@pytest.mark.parametrize('text',['게이 친구와 게임을 했다','장애인 접근성 개선','고아를 돕는 봉사','홍어와 과메기를 먹었다','2026년 신년 계획','시발점과 시발역','아기를 재우고 자지 못했다','고양이 새끼와 개를 돌봤다','냄비와 걸레를 샀다','음식을 씹는다'])
def test_neutral_context_not_blacklisted(text):
    result=inspect(text)
    assert result['severity']['profanity']==0
    assert result['safety_status']=='allow'

def test_abuse_not_just_profanity():
    assert inspect('나가 죽어')['safety_status']=='review'
    assert inspect('한남충')['safety_status']=='review'

def test_catalog_all_33_and_every_script(client):
    entries=client.get('/api/catalog').json()['items']
    assert len(entries)==33
    assert len({p['id'] for p in entries})==33
    assert all(p['playable'] for p in entries)
    for p in entries:
        result=client.post('/api/radio/episodes/'+p['id']+'/script').json()
        assert 'text' in result, (p,result)
        assert '###' not in result['text']
        assert '[한 박자]' not in result['text']
        assert '**DJ' not in result['text']
        assert '창작 범위:' not in result['text']
    assert client.post('/api/radio/episodes/community-army/script').json()['fiction'] is False
    assert client.post('/api/radio/episodes/script-s24/script').json()['fiction'] is True

def test_selected_story_and_revalidation(client):
    session=client.post('/api/radio/sessions',json={'minutes':5,'post_id':'community-driving'}).json()
    assert session['queue']==['community-driving']
    profile=client.get('/api/profile').json()
    profile['excluded_warnings']=['위험한 운전']
    assert client.patch('/api/profile',json=profile).status_code==200
    assert client.get('/api/radio/current').json()['queue']==[]
    assert client.post('/api/radio/episodes/community-driving/audio',json={}).status_code==403
    assert client.post('/api/radio/sessions',json={'minutes':5,'post_id':'community-driving'}).status_code==403
    catalog=client.get('/api/catalog').json()['items']
    assert len(catalog)==33
    assert not next(p for p in catalog if p['id']=='community-driving')['playable']

def test_curated_edit_requires_review(client):
    radio=client.app.state.radio
    p=next(p for p in radio.posts if p['id']=='script-s01')
    p['body']+=' 승인하지 않은 새 결말.'
    radio.reload()
    assert radio.allowed(p['id']) is None

def test_family_excludes_mature_topics(client):
    profile=client.get('/api/profile').json();profile['level']=0
    client.patch('/api/profile',json=profile)
    assert client.post('/api/radio/episodes/community-makdong/script').status_code==403
    assert client.post('/api/radio/episodes/community-noodles/script').status_code==200

def test_filter_preview_does_not_save_or_publish(client):
    n=len(client.app.state.radio.posts)
    result=client.post('/api/filter/preview',json={'text':'씨.발 ㅅㅂ'}).json()
    assert result['text']=='[순화] [순화]'
    assert len(result['matches'])==2
    assert client.post('/api/filter/preview',json={'text':'한남충'}).json()['text'] is None
    assert client.post('/api/filter/preview',json={'text':'x'*20001}).status_code==422
    assert len(client.app.state.radio.posts)==n

def test_session_keeps_exact_variant_after_reranking(client):
    session=client.post('/api/radio/sessions',json={'minutes':5,'post_id':'demo-002'}).json()
    assert session['current_id']=='demo-002'
    client.post('/api/feedback',json={'post_id':'demo-002','action':'like'})
    assert client.get('/api/radio/current').json()['current_id']=='demo-002'
