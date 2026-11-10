"""Replace these ports for licensed sources / reviewed classifiers / cloud speech."""
from typing import Protocol
from pathlib import Path
import json

class SourceAdapter(Protocol):
    def fetch(self) -> list[dict]: ...
class ClassifierAdapter(Protocol):
    def analyze(self, post: dict) -> dict: ...
class ScriptAdapter(Protocol):
    def generate(self, post: dict, body: str) -> str: ...
class TTSAdapter(Protocol):
    def synthesize(self, text: str, voice: str, speed: float) -> dict: ...
class SampleSource:
    def fetch(self):
        return json.loads((Path(__file__).parent.parent / 'fixtures' / 'posts.json').read_text(encoding='utf-8'))
class CommunitySource:
    def fetch(self):
        return json.loads((Path(__file__).parent.parent/'fixtures/community_posts.json').read_text(encoding='utf-8'))
    def reviewed_hashes(self):
        return set(json.loads((Path(__file__).parent.parent/'fixtures/community_reviewed.json').read_text()))
class TemplateDJ:
    def generate(self, post, body):
        if post.get('source') != 'original-fiction':
            notices={'anecdote':'사용자가 제공한 경험담을 각색했습니다. 사건의 진위는 별도로 확인되지 않았습니다.',
                     'fiction':'창작 사연입니다.', 'adaptation':'커뮤니티 소재를 바탕으로 새로 쓴 각색 사연입니다. 대사와 반응에는 창작이 포함되어 있습니다.',
                     'trivia':'사용자가 제공한 글에서 질문을 가져온 잡학 이야기입니다.'}
            return f"{notices.get(post.get('content_kind'), '사용자 제공 사연입니다.')} {post['title']}. {body}"
        return f"온에어 커뮤니티 라디오입니다. 지금부터 들려드릴 이야기는 개발용으로 만든 가상 사연입니다. 제목은 {post['title']}입니다. {body} 여러분이라면 어땠을까요? 다음 이야기에서도 소소한 웃음을 만나 보세요."
class BrowserSpeech:
    def synthesize(self, text, voice, speed):
        return {'mode':'browser_speech','text':text,'voice':voice,'speed':speed,
                'duration_ms':round(len(text)/4.5/speed*1000), 'duration_is_estimate':True,
                'audio_url':None,'timing':[],
                'notice':'브라우저의 로컬 한국어 음성이 필요합니다. 없으면 무음 데모를 직접 선택하세요.'}
