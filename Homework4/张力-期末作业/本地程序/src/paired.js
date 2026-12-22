import {acquire,catalog,remoteBand,packScenes,sliceScenePack} from './imagery.js';
import {seasonal} from './research.js';
import proj4 from 'proj4';
import {utm} from './analysis.js';

const fullPackCache=new Map();
const rgbCache=new Map();

function reportGridKey(report){
 const g=report.research.grid;
 return `${g.epsg}|${g.bounds.join(',')}|${report.years.join(',')}|${report.months.join(',')}`;
}

async function resolveSubScenes(report,c,progress){
 const key=reportGridKey(report);
 if(fullPackCache.has(key)){
  const sliced=sliceScenePack(fullPackCache.get(key),c);
  if(sliced)return sliced;
 }
 if(typeof window!=='undefined'&&typeof window.getCachedScenePack==='function'){
  const cached=await window.getCachedScenePack(report);
  if(cached){
   fullPackCache.set(key,cached);
   const sliced=sliceScenePack(cached,c);
   if(sliced)return sliced;
  }
 }
 // Fallback (e.g. demo pack or imported JSON without local scene cache):
 // acquire on full study grid once so MGRS multi-tile coverage matches report 100%, then cache in memory.
 const g=report.research.grid,gn=g.nx*g.ny;
 const gxy=Array.from({length:gn},(_,i)=>[g.bounds[0]+(i%g.nx+.5)*10,g.bounds[3]-(Math.floor(i/g.nx)+.5)*10]);
 const fullContext={...g,n:gn,xy:gxy,area:new Uint8Array(gn).fill(1),years:report.years,months:report.months};
 const {scenes}=await acquire(fullContext,progress);
 const pack=packScenes(fullContext,scenes);
 if(fullPackCache.size>4)fullPackCache.clear();
 fullPackCache.set(key,pack);
 return sliceScenePack(pack,c);
}

export async function evidence(report,u,width,pair,progress,withMaskData=false){
 const grid=report.research.grid,mask=u.research.masks[width/50-1];if(!mask.length)throw Error('此范围没有候选像元。');
 const mask150=u.research.masks[2]?.length?u.research.masks[2]:mask;
 const cols=mask.map(i=>i%grid.nx),rows=mask.map(i=>Math.floor(i/grid.nx)),
  x0=Math.max(0,Math.min(...cols)-3),y0=Math.max(0,Math.min(...rows)-3),
  nx=Math.min(grid.nx,Math.max(...cols)+4)-x0,ny=Math.min(grid.ny,Math.max(...rows)+4)-y0,n=nx*ny;
 const bounds=[grid.bounds[0]+x0*10,grid.bounds[3]-(y0+ny)*10,grid.bounds[0]+(x0+nx)*10,grid.bounds[3]-y0*10],
  xy=Array.from({length:n},(_,i)=>[bounds[0]+(i%nx+.5)*10,bounds[3]-(Math.floor(i/nx)+.5)*10]);
 const c={...grid,bounds,nx,ny,n,xy,area:new Uint8Array(n).fill(1),years:report.years,months:report.months};
 const scenes=await resolveSubScenes(report,c,progress),[A,B]=report.years.map(y=>scenes[y]),qa=seasonal(A,n),qb=seasonal(B,n),dates=pair?.dates||report.originalDates;
 const oa=A.find(s=>s.date===report.originalDates[0]),ob=B.find(s=>s.date===report.originalDates[1]),chosen=[A.find(s=>s.date===dates[0]),B.find(s=>s.date===dates[1])];
 if(!oa||!ob||chosen.some(s=>!s))throw Error('所选日期未读全，未生成证据图。');
 const global=new Set(mask),s50=new Set(u.research.masks[0]||[]),s100=new Set(u.research.masks[1]||[]),s150=new Set(mask150);
 const globalIdx=Array.from({length:n},(_,i)=>(y0+Math.floor(i/nx))*grid.nx+x0+i%nx);
 const candidate=globalIdx.map(g=>global.has(g));
 const ring=globalIdx.map(g=>s50.has(g)?0:s100.has(g)?1:s150.has(g)?2:-1);
 const common=candidate.map((v,i)=>v&&qa.count[i]>=3&&qb.count[i]>=3&&[oa,ob,...chosen].every(s=>Number.isFinite(s.ndvi[i])));
 let manifest=null;
 try{manifest=await (await fetch('data/jinji-observations.json')).json();}catch{}
 const inside=Boolean(manifest&&grid.epsg===manifest.epsg&&bounds[0]>=manifest.bounds[0]&&bounds[1]>=manifest.bounds[1]&&bounds[2]<=manifest.bounds[2]&&bounds[3]<=manifest.bounds[3]);
 const images=await Promise.all([0,1].map(async k=>{
  const date=dates[k],rgbKey=`${grid.epsg}|${bounds.join(',')}|${date}`;
  let dataUrl=rgbCache.get(rgbKey);
  if(!dataUrl){
   const canvas=document.createElement('canvas');canvas.width=nx;canvas.height=ny;const ctx=canvas.getContext('2d');
   if(inside&&manifest.scenes.some(s=>s.date===date)){
    const img=new Image();img.src=`data/evidence/${date}.png`;await img.decode();
    ctx.drawImage(img,Math.round((bounds[0]-manifest.bounds[0])/10),Math.round((manifest.bounds[3]-bounds[3])/10),nx,ny,0,0,nx,ny);
   }else{
    progress(45+k*25,`读取 ${date} 可见光波段（B4/B3/B2）`);
    const items=await catalog(c,report.years[k],date);
    if(!items.length)throw Error(`${date} 未检索到可见光影像。`);
    const rgb=[new Float32Array(n).fill(NaN),new Float32Array(n).fill(NaN),new Float32Array(n).fill(NaN)];
    const filledValid=new Uint8Array(n);
    for(const item of items){
     if(!['red','green','blue','scl'].every(bName=>item.assets[bName]))continue;
     const v=await Promise.all(['red','green','blue','scl'].map(key=>remoteBand(item.assets[key],c,key!=='scl')));
     for(let i=0;i<n;i++){
      const hasRgb=Number.isFinite(v[0][i])&&Number.isFinite(v[1][i])&&Number.isFinite(v[2][i]);
      const valid=[4,5].includes(v[3][i])&&hasRgb&&v[0][i]>=0;
      if((hasRgb&&!Number.isFinite(rgb[0][i]))||(valid&&!filledValid[i])){
       for(let b=0;b<3;b++)rgb[b][i]=v[b][i];
       if(valid)filledValid[i]=1;
      }
     }
    }
    const pixels=ctx.createImageData(nx,ny);
    for(let i=0;i<n;i++){
     for(let b=0;b<3;b++)pixels.data[i*4+b]=Math.round(Math.max(0,Math.min(1,rgb[b][i]/.3))**(1/2.2)*255)||0;
     pixels.data[i*4+3]=255;
    }
    ctx.putImageData(pixels,0,0);
   }
   dataUrl=canvas.toDataURL();
   if(rgbCache.size>48)rgbCache.clear();
   rgbCache.set(rgbKey,dataUrl);
  }
  return {date,rgb:dataUrl,scl:Array.from(chosen[k].scl),ndvi:Array.from(chosen[k].ndvi),ids:chosen[k].ids,count:Array.from(k?qb.count:qa.count)};
 }));
 const screen = withMaskData ? {
   globalIdx, days:[A,B], original:[oa.ndvi,ob.ndvi], seasonal:[qa.median,qb.median],
   toLonLat:(x,y)=>proj4(utm(grid.epsg),'EPSG:4326',[bounds[0]+10*x,bounds[3]-10*y])
  } : undefined;
 return {screen,nx,ny,bounds,epsg:grid.epsg,candidate,ring,common,images,commonCount:common.filter(Boolean).length,center:proj4(utm(grid.epsg),'EPSG:4326',[(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2])};
}
if(typeof window!=='undefined')window.researchEvidence=evidence;
