import {fromCustomClient} from 'geotiff';
import proj4 from 'proj4';
import {utm} from './analysis.js';
const ENDPOINT='https://earth-search.aws.element84.com/v1/search',COLLECTION='sentinel-2-c1-l2a';
const HOSTS=new Set(['e84-earth-search-sentinel-data.s3.us-west-2.amazonaws.com','e84-earth-search-sentinel-data.s3.amazonaws.com','sentinel-cogs.s3.us-west-2.amazonaws.com','sentinel-cogs.s3.amazonaws.com']);
const catalogCache=new Map();

export async function get(url,options={}){
 let failure;for(let k=0;k<3;k++)try{const r=await fetch(url,{...options,signal:AbortSignal.timeout(45000)});if(!r.ok)throw Error(`数据服务返回 ${r.status}`);return r;}catch(e){failure=e;if(k<2)await new Promise(r=>setTimeout(r,500*(k+1)));}
 throw Error(`影像读取失败，请检查网络后重试。${failure.message}`);
}

export function packScenes(c,scenes){
 const list=c.years.flatMap(y=>scenes[y]||[]),total=c.nx*c.ny,buffer=new ArrayBuffer(list.length*total*5);
 const meta=list.map((s,k)=>{
  new Float32Array(buffer,k*total*5,total).set(s.ndvi);
  new Uint8Array(buffer,k*total*5+total*4,total).set(s.scl);
  return {date:s.date,ids:s.ids};
 });
 return {schema:1,epsg:c.epsg,bounds:[...c.bounds],nx:c.nx,ny:c.ny,years:[...c.years],months:[...c.months],scenes:meta,buffer};
}

export function sliceScenePack(pack,c){
 if(!pack?.buffer||pack.epsg!==c.epsg)return null;
 const b=c.bounds,m=pack.bounds;
 if(b[0]<m[0]||b[1]<m[1]||b[2]>m[2]||b[3]>m[3])return null;
 const total=pack.nx*pack.ny;
 if(pack.buffer.byteLength!==pack.scenes.length*total*5)return null;
 const scenes=Object.fromEntries(c.years.map(y=>[y,[]])),x0=Math.round((b[0]-m[0])/10),y0=Math.round((m[3]-b[3])/10);
 const indices=Int32Array.from({length:c.n},(_,i)=>(y0+Math.floor(i/c.nx))*pack.nx+x0+i%c.nx);
 pack.scenes.forEach((s,k)=>{
  const year=+s.date.slice(0,4),month=+s.date.slice(5,7);
  if(!scenes[year]||month<c.months[0]||month>c.months[1])return;
  const raw=new Float32Array(pack.buffer,k*total*5,total),quality=new Uint8Array(pack.buffer,k*total*5+total*4,total);
  scenes[year].push({...s,ndvi:Float32Array.from(indices,i=>raw[i]),scl:Uint8Array.from(indices,i=>quality[i])});
 });
 return scenes;
}

async function local(c,progress){
 if(c.years[0]!==2024||c.years[1]!==2025||c.months[0]<7||c.months[1]>8)return null;
 const manifest=await (await get(new URL('data/jinji-observations.json',location.href))).json();
 const b=c.bounds,m=manifest.bounds;
 if(c.epsg!==manifest.epsg||b[0]<m[0]||b[1]<m[1]||b[2]>m[2]||b[3]>m[3])return null;
 progress(15,'读取已核验的金鸡湖影像，按当前边界重新计算');
 let binary=await (await get(new URL(manifest.url,location.href))).arrayBuffer();
 if(new Uint8Array(binary)[0]===31)binary=await new Response(new Blob([binary]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
 const total=manifest.nx*manifest.ny;
 if(binary.byteLength!==manifest.scenes.length*total*5)throw Error('影像包校验失败，请重新加载。');
 const scenes=sliceScenePack({...manifest,buffer:binary},c);
 return {scenes,sources:{provider:'已核验 Sentinel-2 裁剪影像；浏览器重新计算',collection:COLLECTION,items:Object.values(scenes).flatMap(a=>a.flatMap(s=>s.ids)),failures:[]}};
}

export async function catalog(c,year,exactDate=null){
 const xs=c.xy.filter((_,i)=>i===0||i===c.nx-1||i===c.n-c.nx||i===c.n-1).map(p=>proj4(utm(c.epsg),'EPSG:4326',p));
 const bbox=[Math.min(...xs.map(p=>p[0]))-.0002,Math.min(...xs.map(p=>p[1]))-.0002,Math.max(...xs.map(p=>p[0]))+.0002,Math.max(...xs.map(p=>p[1]))+.0002];
 const a=String(c.months[0]).padStart(2,'0'),b=String(c.months[1]).padStart(2,'0'),last=new Date(Date.UTC(year,c.months[1],0)).getUTCDate();
 const datetime=exactDate?`${exactDate}T00:00:00Z/${exactDate}T23:59:59Z`:`${year}-${a}-01T00:00:00Z/${year}-${b}-${last}T23:59:59Z`;
 const cacheKey=`${bbox.map(v=>v.toFixed(5)).join(',')}|${datetime}`;
 if(catalogCache.has(cacheKey))return catalogCache.get(cacheKey);
 let url=ENDPOINT+'?'+new URLSearchParams({collections:COLLECTION,bbox:bbox.join(','),limit:'100',datetime}),items=[],visited=new Set();
 for(let p=0;p<10;p++){
  if(visited.has(url))throw Error('目录分页重复。');visited.add(url);
  const data=await (await get(url)).json();items.push(...data.features);
  const next=data.links?.find(l=>l.rel==='next');if(!next){url=null;break;}
  if(!next.href.startsWith(ENDPOINT+'?')||(next.method&&next.method!=='GET'))throw Error('目录返回了不支持的分页。');url=next.href;
 }
 if(url)throw Error('影像过多，请缩短时间窗。');
 const unique=new Map();
 for(const item of items){
  if(!['red','nir','scl'].every(k=>item.assets[k]))continue;
  const p=item.properties,key=p.datetime.slice(0,10)+'|'+(p['grid:code']||p['s2:mgrs_tile']||'');
  const rank=[p['s2:processing_baseline']||'',p.updated||'',item.id].join('|');
  if(!unique.has(key)||rank>unique.get(key).rank)unique.set(key,{rank,item});
 }
 if(unique.size>160)throw Error('候选影像超过 160 景，请缩短时间窗。');
 const sorted=[...unique].sort(([a],[b])=>a.localeCompare(b)).map(([,v])=>v.item);
 if(catalogCache.size>32)catalogCache.clear();
 catalogCache.set(cacheKey,sorted);
 return sorted;
}

function assetURL(asset){let s=asset.href;if(s.startsWith('s3://')){const u=new URL(s);s=`https://${u.hostname}.s3.us-west-2.amazonaws.com${u.pathname}`;}const u=new URL(s);if(u.protocol!=='https:'||!HOSTS.has(u.hostname)||!u.pathname.endsWith('.tif'))throw Error('影像地址不在支持的数据源中。');return s;}

// Single byte ranges; reject truncated/wrong responses before GeoTIFF decoding.
export class RangeClient{
 constructor(url,size){this.url=url;this.size=Number(size);if(!Number.isSafeInteger(this.size)||this.size<=0)throw Error("影像目录缺少有效文件大小。");}
 async request({headers}){
  const [,s,e]=/^bytes=(\d+)-(\d+)$/.exec(headers.Range)||[];if(s===undefined)throw Error('不支持的影像字节范围。');
  const start=+s,end=Math.min(+e,this.size-1),parts=[];const size=this.size;
  for(let p=start;p<=end;p+=524288){const q=Math.min(end,p+524287);let good=false,last;
   for(let k=0;k<3;k++)try{
    const address=this.url+(k?`?range_start=${p}&range_end=${q}`:'');
    const r=await get(address,{headers:{Range:`bytes=${p}-${q}`}}),m=/^bytes (\d+)-(\d+)\/(\d+)$/.exec(r.headers.get('Content-Range')||'');
    const data=await r.arrayBuffer();
    if(r.status!==206||data.byteLength!==q-p+1||(m&&(+m[1]!==p||+m[2]!==q||+m[3]!==size)))throw Error('影像分块不完整，请重试。');
    parts.push(new Uint8Array(data));good=true;break;
   }catch(err){last=err;}
   if(!good)throw last;if(q>=size-1)break;
  }
  const length=parts.reduce((s,a)=>s+a.length,0),bytes=new Uint8Array(length);let cursor=0;for(const a of parts){bytes.set(a,cursor);cursor+=a.length;}
  return {status:206,ok:true,getHeader:n=>n.toLowerCase()==='content-range'?`bytes ${start}-${start+length-1}/${size}`:n.toLowerCase()==='content-type'?'image/tiff':null,getData:async()=>bytes.buffer};
 }
}

export async function remoteBand(asset,c,spectral){
 const tif=await fromCustomClient(new RangeClient(assetURL(asset),asset['file:size']),{blockSize:65536,cacheSize:8,maxRanges:0,allowFullFile:false});
 try{
  const image=await tif.getImage(),epsg=image.getGeoKeys().ProjectedCSTypeGeoKey;
  if(!((epsg>=32601&&epsg<=32660)||(epsg>=32701&&epsg<=32760)))throw Error('当前支持 Sentinel-2 的 UTM 网格。');
  const [left,top]=image.getOrigin(),[dx,dy]=image.getResolution();
  if(dx<=0||dy>=0||image.getFileDirectory().ModelTransformation)throw Error('不支持旋转影像网格。');
  const xy=c.xy.map(p=>epsg===c.epsg?p:proj4(utm(c.epsg),utm(epsg),p));
  const cols=Int32Array.from(xy,p=>Math.floor((p[0]-left)/dx)),rows=Int32Array.from(xy,p=>Math.floor((p[1]-top)/dy));
  let x0=image.getWidth(),y0=image.getHeight(),x1=0,y1=0;
  for(let i=0;i<c.n;i++)if(cols[i]>=0&&cols[i]<image.getWidth()&&rows[i]>=0&&rows[i]<image.getHeight()){x0=Math.min(x0,cols[i]);y0=Math.min(y0,rows[i]);x1=Math.max(x1,cols[i]+1);y1=Math.max(y1,rows[i]+1);}
  const output=new Float32Array(c.n).fill(spectral?NaN:0);if(x1<=x0||y1<=y0)return output;
  const raw=(await image.readRasters({window:[x0,y0,x1,y1],samples:[0]}))[0],nodata=image.getGDALNoData()??0,metadata=asset['raster:bands']?.[0];
  if(spectral&&(!Number.isFinite(metadata?.scale)||!Number.isFinite(metadata?.offset)))throw Error('影像缺少反射率缩放系数。');
  for(let i=0;i<c.n;i++){const x=cols[i]-x0,y=rows[i]-y0;if(x<0||y<0||x>=x1-x0||y>=y1-y0)continue;const v=raw[y*(x1-x0)+x];if(v!==nodata)output[i]=spectral?Math.fround(Math.fround(v*metadata.scale)+metadata.offset):v;}
  return output;
 }finally{await tif.close();}
}

export async function acquire(c,progress,{forceRemote=false,concurrency=4}={}){
 if(!forceRemote){const cached=await local(c,progress);if(cached)return cached;}
 const inventory=[];for(const y of c.years){progress(8,`检索 ${y} 年影像目录`);inventory.push(...await catalog(c,y));}
 if(!inventory.length)throw Error('所选区域和时段没有检索到影像。');
 const results=new Array(inventory.length);
 let nextIndex=0,completed=0,failed=null;
 const workers=Array.from({length:Math.max(1,Math.min(concurrency,inventory.length))},async()=>{
  while(!failed){
   const k=nextIndex++;if(k>=inventory.length)break;
   const item=inventory[k],date=item.properties.datetime.slice(0,10);
   try{
    const [red,nir,scl]=await Promise.all(['red','nir','scl'].map(key=>remoteBand(item.assets[key],c,key!=='scl')));
    const ndvi=Float32Array.from(red,(r,i)=>(scl[i]===4||scl[i]===5)&&r>=0&&nir[i]>=0&&Number.isFinite(r)&&Number.isFinite(nir[i])&&r+nir[i]>0?Math.fround(Math.fround(nir[i]-r)/Math.fround(nir[i]+r)):NaN);
    results[k]={date,ndvi,scl:Uint8Array.from(scl),id:item.id};
    completed++;
    progress(12+Math.floor(completed/inventory.length*60),`读取影像 ${completed}/${inventory.length} · ${date}`);
   }catch(e){
    if(!failed)failed=Error(`${date} 影像未完整读取，本次未生成统计结果。${e.message}`);
   }
  }
 });
 await Promise.all(workers);
 if(failed)throw failed;
 // Deterministic merge strictly in sorted inventory order
 const daily=new Map();
 for(const {date,ndvi,scl,id} of results){
  if(!daily.has(date))daily.set(date,{date,ndvi,scl,ids:[id]});
  else{
   const previous=daily.get(date);
   for(let i=0;i<c.n;i++){
    const take=Number.isFinite(ndvi[i])&&!Number.isFinite(previous.ndvi[i]);
    if(take)previous.ndvi[i]=ndvi[i];
    if(previous.scl[i]===0||take)previous.scl[i]=scl[i];
   }
   previous.ids.push(id);
  }
 }
 const all=[...daily.values()].sort((a,b)=>a.date.localeCompare(b.date));
 return {scenes:Object.fromEntries(c.years.map(y=>[y,all.filter(s=>+s.date.slice(0,4)===y)])),sources:{provider:'Earth Search / Sentinel-2 L2A Collection 1；浏览器计算',collection:COLLECTION,items:inventory.map(i=>i.id),failures:[]}};
}
