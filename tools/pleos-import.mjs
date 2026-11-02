import {writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
export function normalize(brand,payload){
 if(!['hyundai','kia','genesis'].includes(brand))throw Error('Unsupported brand');
 const rows=payload?.data?.vehicles;
 if(!Array.isArray(rows))throw Error('Invalid vehicle response');
 return {schemaVersion:1,source:'pleos-vehicle-data-api',vehicles:rows.map(v=>({
  brand:({hyundai:'현대',kia:'기아',genesis:'제네시스'})[brand],
  model:typeof v.sellname==='string'?v.sellname.slice(0,80):'모름',
  // GN cannot distinguish petrol/diesel/LPG. Do not infer control layout from a name.
  fuel:({EV:'전기',HV:'하이브리드'})[v.type]||'unknown',shift:'unknown',wiper:'unknown'
 }))};
}
export async function importVehicles({brand,token,region,consent,fetcher=fetch}){
 if(region!=='SUPPORTED_EUROPE')throw Error('현재 확인된 Pleos API 지원 지역은 유럽 지원국입니다. 국내는 수동 입력 또는 별도 국내 Developers 연동이 필요합니다.');
 if(consent!==true)throw Error('본인 차량 데이터 공유 동의 확인이 필요합니다.');
 if(!['hyundai','kia','genesis'].includes(brand))throw Error('Unsupported brand');
 if(!token||/[\r\n]/.test(token))throw Error('Valid access token required');
 const response=await fetcher('https://api.pleos.ai/v1/vehicles/consent',{
  headers:{Authorization:`Bearer ${token}`,Brand:brand,'Content-Type':'application/json'},
  redirect:'error',signal:AbortSignal.timeout(10000)
 });
 if(!response.ok)throw Error(`Vehicle API HTTP ${response.status}: 승인·동의·토큰을 확인하세요.`);
 return normalize(brand,await response.json());
}
if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
 try{
  const result=await importVehicles({brand:process.env.PLEOS_BRAND,token:process.env.PLEOS_ACCESS_TOKEN,
   region:process.env.PLEOS_REGION,consent:process.env.PLEOS_CONSENT==='yes'});
  const out=process.argv[2]||'previous-vehicles.json';
  await writeFile(out,JSON.stringify(result,null,2),{mode:0o600,flag:'wx'});
  console.log(`${result.vehicles.length}개 차량 프로필 저장. VIN·토큰·닉네임은 제외했습니다.`);
 }catch(e){console.error(e.message);process.exitCode=1;}
}
