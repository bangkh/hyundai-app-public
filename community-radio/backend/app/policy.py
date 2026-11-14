import hashlib
import re
from .models import Profile
from .profanity import matches, soften_for_speech

AXES = ('profanity','sexual','violence','dark_humor')
WORDS = {'profanity': [('젠장',1),('빌어먹을',2),('씨발',3)],
         'sexual':[('야한 농담',2),('성적 암시',2)],
         'violence':[('피투성이',3),('폭력 묘사',2)],
         'dark_humor':[('블랙코미디',2)]}
PII = re.compile(r'(?:01[016789][ -]?\d{3,4}[ -]?\d{4}|[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|\d{6}-[1-4]\d{6}|\d{2,3}[가-힣]\d{4})')
BLOCK = ('미성년자 성착취','비동의 성적','살해 협박','혐오 선동','불법행위 조장')
REVIEW = ('실명 공개','집 주소','괴롭힘','확인되지 않은 비방')
def digest(text):
    return hashlib.sha256(re.sub(r'\W','',text).encode()).hexdigest()
def inspect(text):
    severity = {axis:max([v for w,v in words if w in text] or [0]) for axis,words in WORDS.items()}
    found=matches(text)
    severity['profanity']=max([severity['profanity']]+[r['level'] for r in found])
    reasons = []
    if PII.search(text): reasons.append('개인정보 패턴')
    reasons += [w for w in BLOCK if w in text]
    if reasons: return dict(severity=severity,safety_status='block',safety_reasons=reasons,classification_confidence=.95)
    reasons = [w for w in REVIEW if w in text] + ['검토 필요 표현: '+r['term'] for r in found if r['action']=='review']
    return dict(severity=severity,safety_status='review' if reasons else 'allow',safety_reasons=reasons,classification_confidence=.8)
class RuleClassifier:
    def __init__(self, trusted_hashes): self.trusted_hashes = trusted_hashes
    def analyze(self, post):
        result = inspect(post['title']+' '+post['body'])
        # Rules are not a general-purpose moderation model: unseen text is fail-closed.
        if digest(post['title']+' '+post['body']) not in self.trusted_hashes and result['safety_status']=='allow':
            result.update(safety_status='review',safety_reasons=['샘플 검증 범위 밖'],classification_confidence=.3)
        return result

def eligible(post, profile: Profile):
    if post['rights_status'] not in ('owned_sample','licensed') or post.get('source_deleted_at'): return None
    if post['safety_status']!='allow' or post['classification_confidence']<.75: return None
    if post['audio_suitability']<45: return None
    # Public demo supports levels 0..2 only; 3/4 never bypass risk or rights checks.
    limit = min(profile.level,2)
    if post.get('min_level',0)>limit: return None
    if set(post.get('content_warnings',[])) & set(profile.excluded_warnings): return None
    body = post['body']
    sev = dict(post['severity'])
    allowed = {a:min(limit,getattr(profile.axes,a)) for a in AXES}
    if any(sev[a]>allowed[a] for a in AXES if a!='profanity'): return None
    if sev['profanity']>allowed['profanity']:
        body=soften_for_speech(body,allowed['profanity'])  # 라디오로 읽을 글이라 [순화] 표시를 남기지 않는다
        if body is None: return None
        for word,score in WORDS['profanity']:
            if score>allowed['profanity']: body=body.replace(word,'이런')
        # Title is not rewritten. Exclude titles exceeding policy.
        if inspect(post['title'])['severity']['profanity']>allowed['profanity']: return None
    final = inspect(post['title']+' '+body)
    if final['safety_status']!='allow' or any(final['severity'][a]>allowed[a] for a in AXES): return None
    return body
