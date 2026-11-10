from datetime import datetime, timezone
from difflib import SequenceMatcher
from uuid import uuid4
from .adapters import SampleSource, CommunitySource, TemplateDJ, BrowserSpeech
from .models import Profile
from .policy import RuleClassifier, digest, eligible, inspect, AXES

class Radio:
    def __init__(self,store):
        self.store=store
        source=SampleSource().fetch()
        self.classifier=RuleClassifier({digest(p['title']+' '+p['body']) for p in source} | CommunitySource().reviewed_hashes())
        source += CommunitySource().fetch()
        self.dj=TemplateDJ(); self.tts=BrowserSpeech()
        self.posts=source
        self.reload()
    def reload(self):
        revoked=self.store.get('revoked',[])
        for p in self.posts:
            try: p.update(self.classifier.analyze(p))
            except Exception: p.update(safety_status='review',safety_reasons=['분류 오류'],classification_confidence=0)
            if p['id'] in revoked: p['rights_status']='prohibited'; p['body']=''; p['title']='삭제된 사연'
    def profile(self): return Profile(**self.store.get('profile',{}))
    def candidates(self,exclude_seen=True,deduplicate=True):
        profile=self.profile(); feedback=self.store.get('feedback',[])
        banned={f['post_id'] for f in feedback if f['action']=='report'}
        seen={f['post_id'] for f in feedback if f['action'] in ('skip','complete')} if exclude_seen else set()
        bias={}; byid={p['id']:p for p in self.posts}
        excluded_clusters={byid[id].get('duplicate_cluster_id') for id in banned|seen if id in byid}
        for f in feedback:
            for tag in byid.get(f['post_id'],{}).get('tags',[]):
                bias[tag]=max(-30,min(30,bias.get(tag,0)+{'like':12,'dislike':-18,'skip':-5,'complete':2,'report':-20}[f['action']]))
        grouped={}
        for p in self.posts: grouped.setdefault(p['source'],[]).append(p['popularity'])
        ranked=[]
        for p in self.posts:
            if p['id'] in banned|seen or p.get('duplicate_cluster_id') in excluded_clusters: continue
            body=eligible(p,profile)
            if body is None: continue
            engagement=100*sum(x<=p['popularity'] for x in grouped[p['source']])/len(grouped[p['source']])
            age=max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(p['created_at'])).total_seconds()/86400)
            parts={'interest':max(0,min(100,(75 if set(p['tags'])&set(profile.interests) else 15)+sum(bias.get(t,0) for t in p['tags']))),
                   'humor':p['humor_score'],'engagement':engagement,'freshness':max(0,100-age*2),'audio':p['audio_suitability']}
            score=sum(parts[k]*w for k,w in zip(parts,[.30,.25,.20,.10,.15]))
            ranked.append({**p,'body':body,'score':round(score,2),'score_parts':parts,'softened':body!=p['body']})
        ranked.sort(key=lambda p:p['score'],reverse=True)
        if not deduplicate: return ranked
        unique=[]
        for p in ranked:
            normalized=''.join(p['body'].split())
            if any(p.get('duplicate_cluster_id') == q.get('duplicate_cluster_id') or digest(p['body'])==digest(q['body']) or SequenceMatcher(None,normalized,''.join(q['body'].split()),autojunk=False).ratio()>.91 for q in unique): continue
            unique.append(p)
        result=[]; counts={}
        while unique:
            best=max(unique,key=lambda p:p['score']-counts.get(p['tags'][0],0)*9)
            unique.remove(best); result.append(best); counts[best['tags'][0]]=counts.get(best['tags'][0],0)+1
        return result
    def allowed(self,id):
        post=next((p for p in self.posts if p['id']==id),None)
        if not post: return None
        reported={f['post_id'] for f in self.store.get('feedback',[]) if f['action']=='report'}
        if any(p['id'] in reported and p.get('duplicate_cluster_id')==post.get('duplicate_cluster_id') for p in self.posts): return None
        body=eligible(post,self.profile())
        return {**post,'body':body} if body is not None else None
    def script(self,id):
        post=self.allowed(id)
        if not post: raise ValueError('현재 정책에서 재생할 수 없는 사연입니다.')
        text=self.dj.generate(post,post['body']); result=inspect(text)
        profile=self.profile()
        if result['safety_status']!='allow' or any(result['severity'][a]>min(profile.level,2,getattr(profile.axes,a)) for a in AXES):
            raise ValueError('대본 최종 정책 검사를 통과하지 못했습니다.')
        return text
    def session(self,minutes,post_id=None):
        queue=[]; total=0
        candidates=self.candidates(False,False) if post_id else self.candidates()
        if post_id:
            candidates=[p for p in candidates if p['id']==post_id]
            if not candidates: raise ValueError('현재 설정에서 재생할 수 없는 사연입니다.')
        for p in candidates:
            duration=round(len(self.script(p['id']))/4.5)
            queue.append(p['id']); total+=duration
            if minutes and total>=minutes*60: break
        session={'id':str(uuid4()),'queue':queue,'minutes':minutes,'estimated_seconds':total,'current_id':queue[0] if queue else None,'char_index':0}
        self.store.put('session',session); return self.revalidate()
    def revalidate(self):
        s=self.store.get('session')
        if not s: return None
        allowed={p['id']:p for p in self.candidates(False,False)}
        s['queue']=[id for id in s['queue'] if id in allowed]
        if s['current_id'] is not None and s['current_id'] not in s['queue']: s.update(current_id=s['queue'][0] if s['queue'] else None,char_index=0)
        self.store.put('session',s)
        return {**s,'episodes':[allowed[id] for id in s['queue']]}
    def revoke(self,id):
        ids=self.store.get('revoked',[])
        if id not in ids: ids.append(id)
        self.store.put('revoked',ids)
        self.reload(); self.revalidate()
