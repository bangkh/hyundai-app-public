(function(root){
'use strict';
const TTL=30*60*1000;
const blankProfile=()=>({brand:'모름',shift:'unknown',wiper:'unknown',fuel:'unknown'});
const demoPack={id:'proposal-grandeur-lpg',name:'그랜저 LPG · 기획서 시연',verified:false,shift:'column',wiper:'left',fuel:'LPG',source:'첨부 기획서 3장 · 실차 검증 전'};
function safe(s){return s.fresh===true&&s.speed===0&&s.parked===true&&s.restricted===false;}
function cards(profile,pack,demo=false){
 if(!pack||(!pack.verified&&!demo))return [{id:'generic',title:'차량 정보를 먼저 확인해요',body:'조작 위치는 연식과 옵션에 따라 달라요. 차량 설명서와 실제 조작부를 확인해 주세요.'}];
 const list=[];
 if(profile.wiper!==pack.wiper)list.push({id:'wiper',title:'와이퍼 위치부터 확인해요',body:pack.wiper==='left'?'이 시연 차의 와이퍼는 왼쪽 레버에 있어요. 오른쪽 변속 레버와 구분해 주세요.':'차량 설명서에서 와이퍼 조작부를 확인해 주세요.'});
 if(profile.shift!==pack.shift)list.push({id:'shift',title:'변속 방식이 달라요',body:'이 시연 차는 위아래로 움직이는 칼럼 레버 방식이에요. 출발 전 P·R·N·D 표시와 설명서를 확인해 주세요.'});
 if(profile.fuel!==pack.fuel)list.push({id:'fuel',title:'이번 차의 연료는 '+pack.fuel,body:'주유 전에 주유구 표시를 확인해 주세요. LPG 차량은 LPG 충전소를 이용해요.'});
 list.push({id:'climate',discoveryPriority:30,title:'알아두면 유용한 공조 기능',body:'앞유리 김서림 제거와 내기·외기 전환 버튼을 미리 찾아보세요. 필요할 때 바로 찾도록 상황 코치에서 안내해 드려요.'});return list;
}
class Session{
 constructor(now=0){this.reset(now);}
 reset(now){this.autoLearning=false;this.interests=new Set();this.signals=new Map();this.lastSignal=new Map();this.started=now;this.profile=blankProfile();this.learned=new Set();this.reviewed=new Set();this.guided=new Map();this.cooldowns=new Map();this.recircSince=null;this.pending=null;this.seq=0;}
 setLearning(enabled){this.autoLearning=enabled===true;if(!this.autoLearning){this.signals.clear();this.lastSignal.clear();}}
 interest(feature,on){if(!['wiper','shift','fuel','climate'].includes(feature))return;if(on)this.interests.add(feature);else this.interests.delete(feature);}
 record(feature,kind,now){
  if(!this.autoLearning||!['wiper','shift','fuel','climate'].includes(feature)||!['guide','question'].includes(kind))return;
  const key=feature+':'+kind,last=this.lastSignal.get(key);
  if(last!==undefined&&now-last<10000)return;
  this.lastSignal.set(key,now);this.signals.set(feature,Math.min(20,(this.signals.get(feature)||0)+(kind==='question'?2:1)));
 }
 recommendations(items){return items.map((c,index)=>{
  const manual=this.interests.has(c.id),n=this.autoLearning?(this.signals.get(c.id)||0):0,done=this.learned.has(c.id);
  const discovery=Number.isFinite(c.discoveryPriority)?Math.max(0,Math.min(30,c.discoveryPriority)):0;
  return {...c,index,score:(manual?1000:0)+discovery+n-(done?60:0),reason:manual?'직접 선택한 관심 기능':done?'직접 조작 확인 · 복습 가능':discovery>0?'알아두면 유용한 기능 · 먼저 살펴보기':n>=3?'반복 질문·안내 요청을 바탕으로 추천':n>0?'최근 관심 기록을 바탕으로 추천':done?'직접 조작 확인 · 복습 가능':'이전 차 설정과 현재 안내 정보 기준'};
 }).sort((a,b)=>b.score-a.score||a.index-b.index);}
 expire(now){if(now-this.started>=TTL){this.reset(now);return true;}return false;}
 guide(feature,now){this.record(feature,'guide',now);this.guided.set(feature,now);this.reviewed.add(feature);}
 observe(feature,{switchChanged=false,targetReached=false,source='unknown'},now){
  const at=this.guided.get(feature);
  if(at!==undefined&&now>=at&&now-at<=30000&&switchChanged&&targetReached&&source==='manual')this.learned.add(feature);
 }
 coach(s,now){
  if(this.expire(now))return null;
  if(!s.fresh||s.recirc!==true)this.recircSince=null;
  else if(this.recircSince===null)this.recircSince=now;
  if(!safe(s)||s.turning===true||s.navSpeaking===true)return null;
  if(this.recircSince!==null&&now-this.recircSince>=600000&&now-(this.cooldowns.get('defog')??-Infinity)>=1200000){
    this.cooldowns.set('defog',now);return {id:'defog',text:'내기순환을 오래 사용 중이에요. 외기 전환과 김서림 제거를 켤까요?'};
  }return null;
 }
 propose(action,s,now){if(!safe(s)||!s.control||action!=='defog')return null;this.pending={id:++this.seq,action,at:now};return this.pending.id;}
 consent(id,s,now){const p=this.pending;this.pending=null;return Boolean(p&&p.id===id&&now>=p.at&&now-p.at<=30000&&safe(s)&&s.control);}
}
function result(s){return `외기 전환: ${s.recirc===false?'확인':'미확인'} / 김서림 제거: ${s.defrost===true?'확인':'미확인'}`;}
const api={Session,safe,cards,demoPack,blankProfile,result,TTL};
if(typeof module!=='undefined')module.exports=api;else root.FirstDriveCore=api;
})(typeof window!=='undefined'?window:globalThis);
