export type Mode='speech'|'silent';
export type State='idle'|'playing'|'paused'|'error';
export const localKoreanVoices=()=>typeof speechSynthesis==='undefined'?[]:speechSynthesis.getVoices().filter(v=>v.lang.toLowerCase().startsWith('ko')&&v.localService);
/** Browser speech provides character boundaries, not PCM waveform data. */
export class RadioAudio {
  state:State='idle'; position=0; text=''; speed=1; mode:Mode='speech';
  private generation=0; private timer?:ReturnType<typeof setInterval>;
  onState:(s:State)=>void=()=>{}; onPosition:(n:number)=>void=()=>{};
  onEnd:()=>void=()=>{}; onError:(s:string)=>void=()=>{};
  setState(s:State){this.state=s;this.onState(s)}
  stop(){this.generation++;clearInterval(this.timer);if(typeof speechSynthesis!=='undefined')speechSynthesis.cancel();this.setState('idle')}
  pause(){if(this.state!=='playing')return;this.stop();this.setState('paused')}
  play(text:string, mode:Mode, speed:number, position=0){
    this.stop();this.text=text;this.position=position;this.mode=mode;this.speed=speed;
    const token=this.generation;
    if(position>=text.length)position=this.position=0;
    this.onPosition(position);
    if(mode==='silent'){
      this.setState('playing');
      this.timer=setInterval(()=>{if(token!==this.generation)return;this.position=Math.min(text.length,this.position+Math.max(1,Math.round(4.5*speed)));this.onPosition(this.position);if(this.position>=text.length){this.stop();this.onEnd()}},1000);
      return;
    }
    const voice=localKoreanVoices()[0];
    if(!voice){this.setState('error');this.onError('로컬 한국어 음성을 찾지 못했습니다. Windows 한국어 음성을 설치하거나 무음 데모를 선택하세요.');return}
    this.setState('playing');
    const chunks=text.slice(position).match(/[^.!?。！？]+[.!?。！？]?/g)||[];
    let offset=position;
    const next=()=>{
      if(token!==this.generation)return;
      const part=chunks.shift();
      if(!part){this.setState('idle');this.onEnd();return}
      const base=offset; const utterance=new SpeechSynthesisUtterance(part);
      utterance.lang='ko-KR';utterance.voice=voice;utterance.rate=speed;
      utterance.onboundary=e=>{if(token===this.generation){this.position=base+e.charIndex;this.onPosition(this.position)}};
      utterance.onend=()=>{if(token===this.generation){offset+=part.length;this.position=offset;this.onPosition(offset);next()}};
      utterance.onerror=e=>{if(token!==this.generation)return;this.stop();this.setState('error');this.onError(`음성 재생 실패: ${e.error}. 재생을 다시 누르거나 무음 데모로 전환하세요.`)};
      speechSynthesis.speak(utterance);
    }; next();
  }
}
