'use strict';
const C=FirstDriveCore,$=id=>document.getElementById(id);
const session=new C.Session(Date.now());
let demo=!window.FirstDriveNative,tab='home',state={fresh:false,speed:null,parked:false,restricted:true,control:false},offset=0,coachText='',pendingId=null,toastTimer;
const now=()=>Date.now()+offset;
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function toast(s){$('toast').textContent=s;$('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').style.display='none',5000);}
function speak(s){if(window.FirstDriveNative)window.FirstDriveNative.speak(s);else if(window.speechSynthesis){speechSynthesis.cancel();const u=new SpeechSynthesisUtterance(s);u.lang='ko-KR';speechSynthesis.speak(u);}}
function baseDemo(){return {source:'demo',fresh:true,speed:0,parked:true,restricted:false,recirc:false,defrost:false,control:true,turning:false,navSpeaking:false};}
function display(){
 const unlocked=C.safe(state);
 $('locked').hidden=unlocked;$('content').hidden=!unlocked;
 document.querySelectorAll('nav>button').forEach(b=>{b.disabled=!unlocked;b.classList.toggle('selected',b.dataset.tab===tab);});
 $('end').disabled=!unlocked;
 $('mode').textContent=demo?'시뮬레이션 · 실제 차량 아님':'Pleos · 실시간 연결 모드';
 $('sim').hidden=!demo;
 $('status').textContent=state.fresh?(unlocked?'● 주차 확인 · 화면 이용 가능':'● 주행 / 주차 미확인 · 화면 잠금'):'○ 차량 정보 없음 · 화면 잠금';
 $('source').textContent='이전 차: '+session.profile.brand+' · 직접 입력';
 if(!unlocked){$('confirm').close();session.pending=null;pendingId=null;return;}
 const pack=demo?C.demoPack:null,cardList=session.recommendations(C.cards(session.profile,pack,demo));
 let html='';
 if(tab==='home')html=`<div class="hero"><div><span class="eyebrow">READY FOR YOUR FIRST DRIVE</span><h1>처음 타도,<br>낯설지 않게.</h1><p>놓치기 쉬운 유용한 기능부터 알아볼까요?</p></div><div class="hero-art">FIRST DRIVE</div></div><div class="note">${demo?'그랜저 LPG 기획서 예시 · 조작 설명은 실차 검증 전입니다.':'차종 데이터팩 미검증 · 구체적인 변속 방향과 조작 위치는 안내하지 않습니다.'}</div><div class="grid">${cardList.map((c,i)=>`<article class="card"><span class="number">CHECK 0${i+1}</span><span class="badge">${esc(c.reason)}</span><h2>${esc(c.title)}</h2><p>${esc(c.body)}</p><button data-guide="${c.id}">${session.reviewed.has(c.id)?'다시 듣기':'안내 듣기'}</button></article>`).join('')}</div>`;
 if(tab==='profile')html=`<span class="eyebrow">YOUR PREVIOUS CAR</span><h1>어떤 차에 익숙한가요?</h1><p>현대·기아뿐 아니라 어떤 브랜드를 탔어도 괜찮아요.<br>기억나는 조작 방식만 골라 주세요.</p><div class="fields">${select('brand','이전 차 브랜드',['모름','현대','기아','제네시스','BMW','벤츠','르노','쉐보레','KG모빌리티','토요타','테슬라','기타'])}${select('shift','변속 방식',[['unknown','모름'],['stick','기어봉'],['dial','돌리는 다이얼·레버'],['column','위아래 칼럼 레버'],['button','버튼']])}${select('wiper','와이퍼 조작 위치',[['unknown','모름'],['right','오른쪽'],['left','왼쪽']])}${select('fuel','연료',[['unknown','모름'],'가솔린','디젤','LPG','하이브리드','전기'])}</div><button class="primary" id="saveProfile">내 차이점 확인하기 →</button><p class="note">국내 현대·기아 Developers는 별도 승인 연동이 필요합니다. 유럽 Pleos API에서 가져온 프로필은 아래에 붙여넣을 수 있어요. 조작부 위치는 직접 확인해 주세요.</p><details><summary>가져온 차량 프로필 적용</summary><p>동봉한 가져오기 도구가 만든 JSON을 붙여넣으세요. 여러 대라면 첫 차량을 적용합니다.</p><textarea id="importJson" aria-label="차량 프로필 JSON" rows="4"></textarea><button id="applyImport">가져온 프로필 적용</button></details>`;
 if(tab==='coach')html=`<span class="eyebrow">CONTEXT COACH</span><h1>필요한 순간에만,<br>한마디.</h1><div class="card"><span class="badge">공조 상태</span><h2>${esc(coachText||'차량 상태를 살펴보고 있어요')}</h2><p>내기순환 ${state.recirc===true?'켜짐':state.recirc===false?'꺼짐':'미확인'} · 앞유리 김서림 제거 ${state.defrost===true?'켜짐':state.defrost===false?'꺼짐':'미확인'}</p><button id="defog" class="primary" ${state.control?'':'disabled'}>외기 전환 · 김서림 제거 제안</button>${!state.control?'<p>현재 차량의 제어 권한 또는 지원 기능이 확인되지 않았어요.</p>':''}</div><p class="note">정차 중 동의한 경우만 공조를 변경합니다. 변속·와이퍼·전조등·도어 잠금은 제어하지 않습니다. 주행 중 음성 코치는 이 MVP에서 비활성화되어 있습니다.</p>`;
 if(tab==='learn')html=`<span class="eyebrow">GETTING FAMILIAR</span><h1>조금씩 익숙해지고 있어요.</h1><div class="grid"><div class="card"><div class="metric">${session.reviewed.size}<small>개</small></div><h2>안내를 확인한 기능</h2><p>안내를 읽은 것과 직접 조작한 것은 구분해요.</p></div><div class="card"><div class="metric">${session.learned.size}<small>개</small></div><h2>직접 조작을 확인한 기능</h2><p>안내 후 30초 안의 스위치 변화와 목표 상태를 함께 확인해요.</p></div></div><div class="note">${demo?'시연 콘솔에서 직접 조작과 자동 작동을 비교할 수 있어요.':'현재 연동에서는 물리 스위치 입력의 출처를 판별할 수 없어 자동 졸업을 하지 않습니다.'}</div><p>자동 실행이나 앱 대행은 졸업 기록에 포함하지 않아요.</p>`;
 if(tab==='learn')html+=`<div class="card"><h2>나에게 맞는 안내 추천</h2><label><input id="autoLearning" type="checkbox" ${session.autoLearning?'checked':''}> 사용 기록으로 자동 학습하기</label><p>안내 요청과 질문을 기기 내에서 집계해 다음 추천 순서를 조정해요. 이전 차 정보를 추측하거나 공조를 자동 실행하지 않아요. 끄면 자동 학습 기록을 삭제해요.</p><h2>직접 관심 기능 선택</h2>${[['wiper','와이퍼'],['shift','변속'],['fuel','연료'],['climate','공조']].map(([id,label])=>`<label><input type="checkbox" data-interest="${id}" ${session.interests.has(id)?'checked':''}> ${label}</label>`).join('')}<p>직접 선택이 최우선이에요. 그다음 알아두면 유용한 기능을 먼저 보여주고, 관심 기록을 반영해요. 직접 조작이 확인된 기능은 복습 순위로 내려가요. 기록은 이번 이용 동안만 유지되며 30분 만료 또는 이용 종료 시 삭제돼요.</p><button id="clearLearning">자동 학습 기록 초기화</button></div>`;
 if(tab==='qa')html=`<span class="eyebrow">ASK YOUR CAR</span><h1>궁금한 것부터 알아봐요.</h1><p>검증된 범위의 정해진 안내만 제공해요.</p>${[['shift','변속 레버가 어디 있나요?'],['wiper','와이퍼는 어떻게 켜나요?'],['fuel','어떤 연료를 넣어야 하나요?'],['climate','김서림 제거를 켜고 싶어요']].map(([id,q])=>`<button class="qa-item" data-question="${id}">${q}　↗</button>`).join('')}<div class="note">음성 인식·Gleo 연동은 미구현입니다. 안내 듣기는 Android 기본 TTS를 사용합니다.</div>`;
 $('content').innerHTML=html;
 document.querySelectorAll('[data-guide]').forEach(b=>b.onclick=()=>{const c=cardList.find(x=>x.id===b.dataset.guide);session.guide(c.id,now());display();speak(c.body);toast('안내 확인 · 직접 조작 확인 전');});
 document.querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>{const all=C.cards(C.blankProfile(),pack,demo);const c=all.find(x=>x.id===b.dataset.question)||all[0];session.record(b.dataset.question,'question',now());toast(c.body);speak(c.body);});
 if($('autoLearning'))$('autoLearning').onchange=e=>{session.setLearning(e.target.checked);display();};
 document.querySelectorAll('[data-interest]').forEach(b=>b.onchange=()=>{session.interest(b.dataset.interest,b.checked);display();});
 if($('clearLearning'))$('clearLearning').onclick=()=>{const enabled=session.autoLearning;session.setLearning(false);session.setLearning(enabled);display();toast('자동 학습 기록을 초기화했어요.');};
 if($('saveProfile'))$('saveProfile').onclick=()=>{for(const k of ['brand','shift','wiper','fuel'])session.profile[k]=$(k).value;tab='home';display();};
 if($('applyImport'))$('applyImport').onclick=()=>{try{const raw=$('importJson').value;if(raw.length>20000)throw Error();const data=JSON.parse(raw);if(data.schemaVersion!==1||data.source!=='pleos-vehicle-data-api'||!Array.isArray(data.vehicles)||!data.vehicles.length)throw Error();const v=data.vehicles[0];if(!['현대','기아','제네시스'].includes(v.brand))throw Error();session.profile={brand:v.brand,shift:'unknown',wiper:'unknown',fuel:['전기','하이브리드'].includes(v.fuel)?v.fuel:'unknown'};display();toast('차량 프로필을 적용했어요. 조작 방식은 직접 선택해 주세요.');}catch(e){toast('가져오기 도구에서 생성한 올바른 프로필 JSON이 필요해요.');}};
 if($('defog'))$('defog').onclick=()=>{
   if(!C.safe(state))return;
   if(!demo){window.FirstDriveNative.requestAction('defog');return;}
   pendingId=session.propose('defog',state,now());if(pendingId!==null)$('confirm').showModal();
 };
}
function select(id,label,items){return `<label>${label}<select id="${id}">${items.map(v=>{const [key,name]=Array.isArray(v)?v:[v,v];return `<option value="${esc(key)}" ${session.profile[id]===key?'selected':''}>${esc(name)}</option>`;}).join('')}</select></label>`;}
function update(){
 const expired=session.expire(now());if(expired){coachText='';toast('이용 시간이 만료되어 기록을 삭제했어요.');}
 const c=session.coach(state,now());if(c){coachText=c.text;speak(c.text);}
 display();
}
window.setMode=function(sim){demo=sim;state=demo?baseDemo():{fresh:false,speed:null,parked:false,restricted:true,control:false};update();};
window.receiveVehicle=function(data){if(demo)return;const changed=JSON.stringify(state)!==JSON.stringify(data);state=data;if(changed)update();};
window.actionResult=function(message){toast(message);if(C.safe(state))speak(message);};
window.clearSession=function(){session.reset(now());coachText='';pendingId=null;$('confirm').close();tab='home';display();};
$('cancel').onclick=()=>{session.pending=null;pendingId=null;$('confirm').close();};
$('confirm').addEventListener('cancel',()=>{session.pending=null;pendingId=null;});
$('accept').onclick=()=>{const ok=session.consent(pendingId,state,now());pendingId=null;$('confirm').close();if(!ok){toast('동의가 만료됐거나 차량 상태가 바뀌었어요.');return;}state.recirc=false;state.defrost=!$('fail').checked;coachText=C.result(state);update();toast(coachText);speak(coachText);};
$('end').onclick=()=>{if(C.safe(state)){window.clearSession();toast('이전 차 정보와 이번 이용 기록을 삭제했어요.');}};
 document.querySelectorAll('nav>button').forEach(b=>b.onclick=()=>{if(C.safe(state)){tab=b.dataset.tab;display();}});
 document.querySelectorAll('[data-scene]').forEach(b=>b.onclick=()=>{
 if(!demo)return;switch(b.dataset.scene){
 case 'park':state=baseDemo();break;
 case 'drive':state={...state,fresh:true,speed:15,parked:false,restricted:true};break;
 case 'unknown':state={...state,fresh:false,speed:null,parked:false};break;
 case 'denied':state={...baseDemo(),control:false};tab='coach';break;
 case 'rain':state={...baseDemo(),recirc:true};session.recircSince=now()-600001;session.cooldowns.delete('defog');tab='coach';break;
 case 'manual':case 'auto':session.observe('wiper',{switchChanged:true,targetReached:true,source:b.dataset.scene==='manual'?'manual':'auto'},now());tab='learn';break;
 }update();
 });
setInterval(()=>{const expired=session.expire(now());if(expired){coachText='';tab='home';display();}const c=session.coach(state,now());if(c){coachText=c.text;speak(c.text);if(tab==='coach')display();}},1000);
window.setMode(demo);
