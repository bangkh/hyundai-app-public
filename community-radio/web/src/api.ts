export async function api<T=any>(path:string,method='GET',data?:unknown):Promise<T>{
  const response=await fetch('/api'+path,{method,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data),signal:AbortSignal.timeout(15000)});
  if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(typeof body.detail==='string'?body.detail:`요청 실패 (${response.status})`)}
  return response.json();
}
export const levels=['패밀리','순한맛','보통맛','매운맛','원문 중심'];
export const topics=['일상','직장','연애','자동차','게임','IT','미스터리','반려동물','군대','역사소설','잡학'];
export interface Profile {interests:string[];level:number;axes:Record<string,number>;excluded_warnings:string[]}
export interface Post {content_kind:string;content_warnings:string[];editorial_note:string;id:string;title:string;body:string;tags:string[];score:number;score_parts:Record<string,number>;softened:boolean;severity:Record<string,number>;rights_reference:string;source_author_display:string}
export interface Session {id:string;queue:string[];episodes:Post[];minutes:number;estimated_seconds:number;current_id:string|null;char_index:number}
