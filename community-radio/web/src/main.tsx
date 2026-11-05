import React,{useEffect,useRef,useState} from 'react';
import{createRoot}from'react-dom/client';
import{api,levels,topics,Profile,Post,Session}from'./api';
import{RadioAudio,localKoreanVoices,Mode,State}from'./audio';
import './style.css';
function App(){
 const[profile,setProfile]=useState<Profile|null>(null),[posts,setPosts]=useState<Post[]>([]),[session,setSession]=useState<Session|null>(null);
 const[tab,setTab]=useState('라디오'),[minutes,setMinutes]=useState(5),[state,setState]=useState<State>('idle'),[mode,setMode]=useState<Mode>('speech'),[speed,setSpeed]=useState(1);
 const[error,setError]=useState(''),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false),[script,setScript]=useState(''),[position,setPosition]=useState(0),[voices,setVoices]=useState(0),[total,setTotal]=useState(0);
 const engine=useRef(new RadioAudio()),live=useRef<Session|null>(null),epoch=useRef(0),lastSave=useRef(0);
 live.current=session;
 const current=session?.episodes.find(p=>p.id===session.current_id);
 async function refresh(){const[p,feed,s]=await Promise.all([api<Profile>('/profile'),api('/posts'),api<Session|null>('/radio/current')]);setProfile(p);setPosts(feed.items);setTotal(feed.total);setSession(s);if(s)setPosition(s.char_index)}
 useEffect(()=>{refresh().catch(e=>setError('서버 연결 실패: '+e.message));const update=()=>setVoices(localKoreanVoices().length);update();if(typeof speechSynthesis!=='undefined')speechSynthesis.addEventListener('voiceschanged',update);return()=>{engine.current.stop();if(typeof speechSynthesis!=='undefined')speechSynthesis.removeEventListener('voiceschanged',update)}},[]);
 useEffect(()=>{const e=engine.current;e.onState=setState;e.onError=setError;e.onPosition=n=>{setPosition(n);if(Date.now()-lastSave.current>4000){lastSave.current=Date.now();saveProgress(n)}};e.onEnd=()=>advance('complete');},[session,mode,speed]);
 function stop(){epoch.current++;engine.current.stop()}
 async function saveProgress(n:number){const s=live.current;if(s?.current_id)try{await api(`/radio/sessions/${s.id}`,'PATCH',{post_id:s.current_id,char_index:n})}catch(e){setError((e as Error).message)}}
 async function task(fn:()=>Promise<void>){setBusy(true);setError('');try{await fn()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function begin(){stop();await task(async()=>{const s=await api<Session>('/radio/sessions','POST',{minutes});setSession(s);setScript('');setPosition(0);setNotice(s.queue.length?`${s.queue.length}편을 편성했습니다. 재생 버튼을 눌러 시작하세요.`:'현재 설정에 맞는 새 사연이 없습니다. 청취 이력을 지우거나 관심사를 바꿔 보세요.');})}
 async function play(){
  if(state==='playing'){engine.current.pause();await saveProgress(engine.current.position);return}
  if(!session?.current_id)return;
  const token=++epoch.current;
  await task(async()=>{const a=await api(`/radio/episodes/${session.current_id}/audio`,'POST',{voice:'ko-KR',speed});if(token!==epoch.current)return;setScript(a.text);engine.current.play(a.text,mode,speed,position)});
 }
 async function advance(action:'skip'|'complete'='skip',previous=false){
  const s=live.current;if(!s?.current_id)return;const originalId=s.current_id;
  const wasPlaying=engine.current.state==='playing'||action==='complete';stop();
  await task(async()=>{
   if(!previous)await api('/feedback','POST',{post_id:s.current_id,action});
   const fresh=await api<Session>(`/radio/sessions/${s.id}`);let index=fresh.queue.indexOf(originalId)+(previous?-1:1);
   if(index>=fresh.queue.length){setPosition(0);setScript('');if(s.minutes===0){const next=await api<Session>('/radio/sessions','POST',{minutes:0});setSession(next);setNotice(next.queue.length?'다음 방송을 편성했습니다. 재생을 눌러 주세요.':'새 사연을 모두 들었습니다.');}else{await api(`/radio/sessions/${s.id}`,'PATCH',{post_id:null,char_index:0});setSession({...fresh,current_id:null});setNotice('방송을 모두 들었습니다. 새로운 방송을 편성해 보세요.');}return}
   index=Math.max(0,index);const id=fresh.queue[index];setSession({...fresh,current_id:id,char_index:0});setPosition(0);setScript('');
   await api(`/radio/sessions/${s.id}`,'PATCH',{post_id:id,char_index:0});
   if(wasPlaying){const token=epoch.current;const a=await api(`/radio/episodes/${id}/audio`,'POST',{voice:'ko-KR',speed});if(token===epoch.current){setScript(a.text);engine.current.play(a.text,mode,speed)}}
  });
 }
 async function feedback(action:'like'|'dislike'|'report'){
  if(!current)return;const id=current.id;if(action==='report')stop();
  await task(async()=>{await api('/feedback','POST',{post_id:id,action});setNotice(action==='report'?'이 기기에서 숨겼습니다. 외부 운영자에게 전송되지는 않습니다.':'취향을 반영했습니다. 수위는 자동으로 바뀌지 않습니다.');await refresh();if(action==='report'){setPosition(0);setScript('')}})
 }
 async function settings(p:Profile){stop();setScript('');setPosition(0);await task(async()=>{await api('/profile','PATCH',p);if(session?.current_id)await api(`/radio/sessions/${session.id}`,'PATCH',{post_id:session.current_id,char_index:0}).catch(()=>{});await refresh();setNotice('설정을 저장하고 방송 큐를 다시 검사했습니다. 재생을 눌러 이어 들으세요.');})}
 return <div className="shell">
  <aside><a className="brand" href="#"><span className="brand-icon">◉</span> 온에어<span className="brand-en">COMMUNITY RADIO</span></a><div className="nav">{['라디오','취향 설정','서비스 안내'].map(t=><button key={t} aria-label={t} className={tab===t?'active':''} onClick={()=>setTab(t)}><span>{t==='라디오'?'◷':t==='취향 설정'?'☷':'ⓘ'}</span>{t}</button>)}</div><div className="sidebar-note"><span className="status-dot"/> LOCAL DEMO<p>소소한 이야기,<br/>나에게 맞는 온도.</p><small>가상 사연 120편<br/>외부 커뮤니티 미연결</small></div></aside>
  <main><header><span>나만의 주파수를 찾는 시간</span><span className="pill">샘플 방송 · PC 데모</span></header>
  {error&&<div role="alert" className="alert">{error}<button onClick={()=>setError('')} aria-label="오류 닫기">×</button></div>}
  {notice&&<div role="status" className="notice">{notice}</div>}
  {tab==='라디오'?<>
   <section className="intro"><div><div className="eyebrow">YOUR DAILY FREQUENCY</div><h1>오늘은 어떤 이야기<br/>듣고 싶으세요?</h1><p>취향에 맞춘 사연과 함께, 잠깐 쉬어 가요.</p></div><div className="edition">ON AIR<span>01</span><small>나만의 커뮤니티 라디오</small></div></section>
   <div className="content-grid"><section className="player card"><div className="card-top"><span className="eyebrow">NOW PLAYING</span><span className="pill">{profile?levels[profile.level]:'연결 중'}</span></div>
    <div className={'record '+(state==='playing'?'playing':'')}><div className="record-core"><span>on</span><strong>air.</strong><small>STORIES FOR YOU</small></div></div>
    <div className="player-title"><div className="eyebrow">{current?current.tags.join(' · '):'당신의 첫 번째 방송'}</div><h2>{current?.title||'일상에 웃음 한 스푼'}</h2><p>{mode==='silent'?'무음 데모 · 음성 없이 재생 흐름만 시연':voices?'기기 한국어 음성 · 템플릿 DJ':'한국어 로컬 음성 확인 필요'}</p></div>
    <div className="progress-track"><div style={{width:`${script?position/script.length*100:0}%`}}/></div><div className="progress-caption"><span>{state==='playing'?'재생 중':state==='paused'?'일시정지':'재생 대기'}</span><span>{script?Math.round(position/script.length*100):0}% · 문자 기준</span></div>
    <div className="controls"><button aria-label="이전 사연" disabled={!current||busy} onClick={()=>advance('skip',true)}>❮❮</button><button className="play" aria-label={state==='playing'?'일시정지':'재생'} disabled={!current||busy} onClick={play}>{state==='playing'?'Ⅱ':'▶︎'}</button><button aria-label="다음 사연" disabled={!current||busy} onClick={()=>advance()}>❯❯</button></div>
    <div className="feedback"><button disabled={!current||busy} onClick={()=>feedback('like')}>♡ 좋아요</button><button disabled={!current||busy} onClick={()=>feedback('dislike')}>− 취향 아님</button><button disabled={!current||busy} onClick={()=>feedback('report')}>⚑ 신고</button></div>
    <div className="audio-options"><label>재생 방식<select value={mode} onChange={e=>{stop();setMode(e.target.value as Mode)}}><option value="speech">기기 한국어 음성</option><option value="silent">무음 데모 (소리 없음)</option></select></label><label>속도<select value={speed} onChange={e=>{stop();setSpeed(Number(e.target.value))}}>{[.75,1,1.25,1.5].map(v=><option value={v} key={v}>{v}×</option>)}</select></label></div>
    <button className="lower" disabled={!profile||profile.level===0||busy} onClick={()=>profile&&settings({...profile,level:0})}>수위 즉시 낮추기 · 패밀리</button>
   </section>
   <div className="right-col"><section className="card setup"><div className="card-top"><h2>나의 방송 만들기</h2><span className="tiny">01 / 편성</span></div><p>듣고 싶은 만큼, 편안한 온도로.</p><label className="label">청취 시간</label><div className="segmented">{[5,10,20,0].map(m=><button className={minutes===m?'selected':''} key={m} onClick={()=>setMinutes(m)}>{m?m+'분':'연속'}</button>)}</div><label className="label">관심 있는 이야기</label><div className="chips">{topics.map(t=><button disabled={!profile||busy} className={profile?.interests.includes(t)?'selected':''} key={t} onClick={()=>profile&&settings({...profile,interests:profile.interests.includes(t)?profile.interests.filter(x=>x!==t):[...profile.interests,t]})}>{t}</button>)}</div><button className="primary" disabled={busy||!profile} onClick={begin}>{busy?'준비 중…':'방송 편성하기'} <span>↗︎</span></button><small>분량은 기본 속도 기준 추정치입니다. 재생은 직접 시작해 주세요.</small></section>
   <section className="card queue"><div className="card-top"><h2>{session?'방송 큐':'지금 추천하는 이야기'}</h2><span className="tiny">{session?session.queue.length:total}편</span></div><div className="queue-list">{(session?session.episodes:posts.slice(0,6)).map((p,i)=><div className={'queue-item '+(p.id===current?.id?'current':'')} key={p.id}><span className="number">{String(i+1).padStart(2,'0')}</span><div><h3>{p.title}</h3><small>{p.tags.join(' · ')} {p.softened?'· 표현 순화':''}</small></div><span className="queue-dot">{p.id===current?.id?'◉':'·'}</span></div>)}{!posts.length&&<p>재생 가능한 사연이 없습니다.</p>}</div></section></div></div>
   {current&&<details className="card transcript"><summary>대본 미리보기 · 출처와 추천 근거</summary><p><b>개발용 가상 사연</b> · {current.rights_reference}</p><button disabled={busy} onClick={()=>task(async()=>{const a=await api(`/radio/episodes/${current.id}/script`,'POST');setScript(a.text)})}>대본 불러오기</button><p className="script">{script||'대본 불러오기를 누르면 최종 정책 검사를 거친 대본을 확인할 수 있습니다.'}</p><small>추천 점수 {current.score} / 관심사 {Math.round(current.score_parts.interest)} · 유머 {current.score_parts.humor} · 오디오 {current.score_parts.audio}. 점수는 샘플 휴리스틱이며 실측 재미 평가가 아닙니다.</small></details>}
  </>:tab==='취향 설정'?<section className="settings card"><div className="eyebrow">TUNE YOUR RADIO</div><h1>이야기의 온도</h1><p>표현 수위를 낮추면 재생이 멈추고 현재 방송도 다시 검사합니다.</p><div className="level-list">{levels.map((l,i)=><button disabled={!profile||busy||i>2} className={profile?.level===i?'selected':''} onClick={()=>profile&&settings({...profile,level:i})} key={l}><b>{i} · {l}</b><span>{i>2?'정책·연령 확인 전 잠금':i===0?'욕설 없이 편안하게':i===1?'가벼운 표현까지':'일상적인 비속어 일부 허용'}</span></button>)}</div><h2>표현별 최대 허용 단계</h2><p>실제 허용 범위는 전체 수위와 아래 설정 중 더 낮은 값입니다.</p>{[['profanity','욕설'],['sexual','성적 표현'],['violence','폭력 묘사'],['dark_humor','블랙코미디']].map(([key,label])=><label className="axis" key={key}>{label}<select disabled={!profile||busy} value={profile?.axes[key]??0} onChange={e=>profile&&settings({...profile,axes:{...profile.axes,[key]:Number(e.target.value)}})}>{[0,1,2,3,4].map(n=><option key={n}>{n}</option>)}</select></label>)}<h2>청취 데이터 관리</h2><p>프로필과 피드백은 이 PC의 SQLite에 저장됩니다. 외부로 전송하지 않습니다.</p><button disabled={busy} onClick={()=>{stop();task(async()=>{await api('/profile/history','DELETE');setScript('');setPosition(0);await refresh();setNotice('청취 이력과 방송 큐를 삭제했습니다. 취향 설정은 유지했습니다.')})}}>청취 이력 삭제</button></section>:<section className="settings card"><div className="eyebrow">ABOUT THIS DEMO</div><h1>이야기는 가상,<br/>취향은 나답게.</h1><p>24가지 직접 만든 이야기의 120개 변형을 사용합니다. 실제 커뮤니티 글은 수집하지 않습니다.</p><h2>현재 동작하는 기능</h2><p>관심사 추천, 수위 및 권리 필터, 방송 편성, 피드백 저장, 기기 음성 재생입니다. DJ 대본은 정해진 템플릿이며 LLM을 호출하지 않습니다.</p><h2>음성에 대해</h2><p>설치된 로컬 한국어 음성이 있을 때만 실제 음성을 재생합니다. 무음 데모에는 소리가 없습니다. 원판은 재생 상태 표시이며 실제 음성 파형이 아닙니다.</p><h2>신고와 차량 연결</h2><p>신고는 로컬 숨김 처리입니다. 운영자 전송은 연결되지 않았습니다. Pleos SDK, 실제 차량, 주행 상태, 외부 API와 연결되지 않은 PC 데모입니다.</p><h2>잠겨 있는 수위</h2><p>매운맛·원문 중심은 공개 배포 정책 및 연령 확인 방식 검증 전 사용할 수 없습니다. 어떤 단계에서도 위험 콘텐츠 차단은 유지됩니다.</p></section>}
  <footer>온에어 / COMMUNITY RADIO <span>직접 만든 가상 사연 · 외부 API 비용 없음</span></footer>
  </main>
 </div>
}
createRoot(document.getElementById('root')!).render(<App/>);
