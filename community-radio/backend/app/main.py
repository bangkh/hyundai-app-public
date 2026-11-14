import os
import secrets
import threading
from pathlib import Path
from fastapi import FastAPI, HTTPException, Header, Request, Depends
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from .store import Store
from .service import Radio
from .models import FilterPreview, Profile, Feedback, SessionRequest, Progress, AudioRequest, FeedResponse, SessionResponse, ScriptResponse, AudioResponse

def create_app(db_path=None):
    app=FastAPI(title='Community Radio — local sample MVP',version='0.1.0')
    radio=Radio(Store(db_path or os.environ.get('RADIO_DB','radio.sqlite3')))
    app.state.radio=radio
    lock=threading.RLock()
    @app.middleware('http')
    async def local_only(request:Request,call_next):
        origin=request.headers.get('origin')
        if origin and origin not in ('http://localhost:5173','http://127.0.0.1:5173','http://localhost:8000','http://127.0.0.1:8000'):
            return JSONResponse({'detail':'로컬 데모 Origin만 허용합니다.'},status_code=403)
        host=request.headers.get('host','').split(':')[0]
        if host not in ('localhost','127.0.0.1','testserver'):
            return JSONResponse({'detail':'로컬 전용 서버입니다.'},status_code=403)
        return await call_next(request)
    def admin(x_admin_token: str = Header('')):
        token=os.getenv('RADIO_ADMIN_TOKEN','')
        if not token or not secrets.compare_digest(token,x_admin_token): raise HTTPException(403,'관리 API가 잠겨 있습니다.')
    def check(id):
        if not radio.allowed(id): raise HTTPException(403,'권리 또는 현재 콘텐츠 정책에서 제외된 사연입니다.')
    @app.get('/api/health')
    def health(): return {'status':'ok','source':'owned_sample','classifier':'fixture-scoped rules','tts':'browser local Korean voice / explicit silent demo','max_level':2}
    @app.get('/api/profile',response_model=Profile)
    def profile(): return radio.profile()
    @app.patch('/api/profile',response_model=Profile)
    def update_profile(p:Profile):
        if p.level>2: raise HTTPException(422,'매운맛·원문 중심은 연령 및 플랫폼 정책 확인 전 비활성입니다.')
        with lock:
            radio.store.put('profile',p.model_dump()); radio.revalidate()
        return p
    @app.get('/api/posts',response_model=FeedResponse)
    def posts(offset:int=0,limit:int=30):
        if offset<0 or not 1<=limit<=150: raise HTTPException(422,'페이지 범위 오류')
        all_posts=radio.candidates()
        return {'items':all_posts[offset:offset+limit],'total':len(all_posts),'sample_total':len(radio.posts)}
    @app.post('/api/filter/preview')
    def filter_preview(req:FilterPreview):
        from .policy import inspect
        from .profanity import matches, soften
        before=inspect(req.text)
        limit=min(radio.profile().level,radio.profile().axes.profanity,2)
        cleaned=soften(req.text,limit)
        after=inspect(cleaned)
        return {'matches':[{'term':r['term'],'level':r['level'],'action':r['action']} for r in matches(req.text)],
                'before':before, 'after':after,
                'text':cleaned if before['safety_status']=='allow' and after['safety_status']=='allow' else None,
                'notice':'단어 규칙 미리보기입니다. 원문을 저장하거나 재생 승인하지 않습니다.'}
    @app.get('/api/catalog')
    def catalog():
        available={p['id'] for p in radio.candidates(False)}
        return {'items':[{'id':p['id'],'title':p['title'],'tags':p['tags'],
                         'content_kind':p.get('content_kind','fiction'),
                         'content_warnings':p.get('content_warnings',[]),
                         'playable':p['id'] in available,
                         'status': '재생 가능' if p['id'] in available else '수위·제외 소재·검토·권리·신고 설정으로 재생 제외'}
                         for p in radio.posts if p['source']!='original-fiction']}
    @app.post('/api/ingest/demo' ,dependencies=[Depends(admin)])
    def ingest():
        radio.reload(); return {'count':len(radio.posts)}
    @app.post('/api/posts/{id}/analyze',dependencies=[Depends(admin)])
    def analyze(id:str):
        p=next((p for p in radio.posts if p['id']==id),None)
        if not p: raise HTTPException(404,'없는 사연')
        radio.reload(); return {k:p[k] for k in ('severity','safety_status','safety_reasons','classification_confidence')}
    @app.delete('/api/posts/{id}',dependencies=[Depends(admin)])
    def revoke(id:str):
        with lock: radio.revoke(id)
        return {'revoked':id,'audio_cache':'none'}
    @app.post('/api/radio/sessions',response_model=SessionResponse)
    def session(req:SessionRequest):
        with lock:
            try: return radio.session(req.minutes,req.post_id)
            except ValueError as e: raise HTTPException(403,str(e))
    @app.get('/api/radio/current',response_model=SessionResponse | None)
    def current(): return radio.revalidate()
    @app.get('/api/radio/sessions/{id}',response_model=SessionResponse)
    def get_session(id:str):
        s=radio.revalidate()
        if not s or s['id']!=id: raise HTTPException(404,'현재 세션이 아닙니다.')
        return s
    @app.patch('/api/radio/sessions/{id}')
    def progress(id:str,p:Progress):
        with lock:
            s=radio.store.get('session')
            if not s or s['id']!=id or (p.post_id is not None and p.post_id not in s['queue']): raise HTTPException(404,'세션 또는 사연 없음')
            if p.post_id is not None: check(p.post_id)
            s.update(current_id=p.post_id,char_index=min(p.char_index,len(radio.script(p.post_id))) if p.post_id else 0)
            radio.store.put('session',s)
        return {'saved':True}
    @app.post('/api/radio/episodes/{id}/script',response_model=ScriptResponse)
    def script(id:str):
        try: return {'text':radio.script(id),'provider':'reviewed-script' if id.startswith(('community-','script-')) else 'template','fiction':(radio.allowed(id) or {}).get('content_kind','fiction') in ('fiction','adaptation')}
        except ValueError as e: raise HTTPException(403,str(e))
    @app.post('/api/radio/episodes/{id}/audio',response_model=AudioResponse)
    def audio(id:str,req:AudioRequest):
        try: return radio.tts.synthesize(radio.script(id),req.voice,req.speed)
        except ValueError as e: raise HTTPException(403,str(e))
    @app.post('/api/feedback')
    def feedback(f:Feedback):
        if not any(p['id']==f.post_id for p in radio.posts): raise HTTPException(404,'없는 사연')
        with lock:
            records=radio.store.get('feedback',[])
            # One current rating per post; replayed clicks cannot inflate preference.
            if f.action in ('like','dislike'): records=[r for r in records if not (r['post_id']==f.post_id and r['action'] in ('like','dislike'))]
            if f.model_dump() not in records: records.append(f.model_dump())
            radio.store.put('feedback',records[-5000:]); radio.revalidate()
        return {'saved':True,'local_only':True}
    @app.delete('/api/profile/history')
    def delete_history():
        with lock:
            radio.store.delete('feedback'); radio.store.delete('session')
        return {'deleted':['feedback','session'],'profile_preserved':True}
    dist=Path(__file__).resolve().parents[2]/'web'/'dist'
    if dist.exists(): app.mount('/',StaticFiles(directory=dist,html=True),name='web')
    return app
app=create_app()
