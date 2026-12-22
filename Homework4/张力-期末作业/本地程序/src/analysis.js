import proj4 from 'proj4';
import {supplement} from './research.js';
import GeoJSONReader from 'jsts/org/locationtech/jts/io/GeoJSONReader.js';
import GeoJSONWriter from 'jsts/org/locationtech/jts/io/GeoJSONWriter.js';
import Coordinate from 'jsts/org/locationtech/jts/geom/Coordinate.js';
import IndexedPointInAreaLocator from 'jsts/org/locationtech/jts/algorithm/locate/IndexedPointInAreaLocator.js';
import BufferOp from 'jsts/org/locationtech/jts/operation/buffer/BufferOp.js';
import BufferParameters from 'jsts/org/locationtech/jts/operation/buffer/BufferParameters.js';
import LengthIndexedLine from 'jsts/org/locationtech/jts/linearref/LengthIndexedLine.js';
import 'jsts/org/locationtech/jts/monkey.js';

export const VERSION='2.1.0-research';
export const WIDTHS=[50,100,150];
const reader=new GeoJSONReader(),writer=new GeoJSONWriter();
const assert=(condition,message)=>{if(!condition)throw Error(message);};
export const utm=epsg=>`+proj=utm +zone=${epsg%100} ${epsg>=32700?'+south ':''}+datum=WGS84 +units=m +no_defs`;
function mapCoordinates(a,fn){return typeof a[0]==='number'?fn(a):a.map(b=>mapCoordinates(b,fn));}
function project(g,fn){return g.type==='GeometryCollection'?{type:g.type,geometries:g.geometries.map(v=>project(v,fn))}:{type:g.type,coordinates:mapCoordinates(g.coordinates,fn)};}
function envelope(g){const e=g.getEnvelopeInternal();return [e.getMinX(),e.getMinY(),e.getMaxX(),e.getMaxY()];}
function roundEven(x){const f=Math.floor(x);return x-f===.5?(f%2?f+1:f):Math.round(x);}
function normalize(obj){
 assert(obj&&typeof obj==='object','请绘制区域或上传 WGS84 GeoJSON / KML。');
 if(obj.crs)assert(/4326|CRS84/.test(JSON.stringify(obj.crs)),'边界须使用 WGS84 经纬度。');
 if(obj.type==='Feature')return normalize(obj.geometry);
 if(obj.type==='FeatureCollection'){
  assert(obj.features?.length>0&&obj.features.length<=100,'支持 1–100 个面要素或一条连续线路。');
  const gs=obj.features.map(normalize);
  assert(gs.length===1||gs.every(g=>g.type!=='LineString'),'线路一次只能分析一条。');
  return gs.length===1?gs[0]:writer.write(gs.map(g=>reader.read(g)).reduce((a,b)=>a.union(b)));
 }
 assert(['Polygon','MultiPolygon','LineString'].includes(obj.type),'支持 Polygon、MultiPolygon 或 LineString。');
 let nodes=0;
 const g=project(obj,p=>{nodes++;assert(p.length>=2&&p.slice(0,2).every(Number.isFinite),'坐标必须是有限数值。');assert(Math.abs(p[0])<=180&&p[1]>=-56&&p[1]<=82,'坐标应为 [经度, 纬度]，纬度为 −56° 至 82°。');return p.slice(0,2);});
 assert(nodes<=5000,'边界超过 5000 个节点，请先简化。');
 return g;
}
export function validate(payload){
 assert(payload&&typeof payload==='object','分析参数无效。');
 assert(JSON.stringify(payload).length<=2000000,'边界文件超过 2 MB。');
 const geometry=normalize(payload.geometry),raw=reader.read(geometry);
 assert(!raw.isEmpty()&&raw.isValid(),'边界无效，请检查自交、闭合与空几何。');
 const bbox=envelope(raw);assert(bbox[2]-bbox[0]<=1&&bbox[3]-bbox[1]<=1,'边界跨度须在 1° 以内。');
 const center=raw.getCentroid().getCoordinate(),epsg=(center.y>=0?32600:32700)+Math.min(60,Math.floor((center.x+180)/6)+1);
 const forward=p=>proj4('EPSG:4326',utm(epsg),p).map(v=>Math.round(v*1e6)/1e6),inverse=p=>proj4(utm(epsg),'EPSG:4326',p);
 const projected=reader.read(project(geometry,forward)),kind=geometry.type==='LineString'?'line':'polygon';
 const years=[Number(payload.yearBefore),Number(payload.yearAfter)],months=[Number(payload.monthStart??7),Number(payload.monthEnd??8)];
 const threshold=Number(payload.threshold??.03),maxGap=Number(payload.maxGap??7),side=payload.side??'both';
 const now=new Date();
 assert(years.every(Number.isInteger)&&years[0]>=2017&&years[0]<years[1]&&years[1]<=now.getUTCFullYear(),'请选择 2017 年起的两个不同年份，后期须晚于前期。');
 assert(months.every(Number.isInteger)&&months[0]>=1&&months[1]<=12&&months[0]<=months[1]&&months[1]-months[0]<=2,'请选择两年相同的连续 1–3 个月。');
 assert(Date.UTC(years[1],months[0]-1,1)<=now.getTime(),'后期时间窗尚未开始。');
 assert(Number.isFinite(threshold)&&threshold>=.005&&threshold<=.2&&Number.isInteger(maxGap)&&maxGap>=0&&maxGap<=15,'阈值须为 0.005–0.2，日期间隔须为 0–15 天。');
 assert(['both','left','right'].includes(side),'请选择线路左侧、右侧或两侧。');
 let footprint=projected;
 if(kind==='line'){
  assert(projected.isSimple()&&projected.getLength()>=80&&projected.getLength()<=10000,'线路须不自交，长度为 80 米至 10 千米。');
  const params=new BufferParameters();params.setQuadrantSegments(16);params.setSingleSided(side!=='both');
  footprint=BufferOp.bufferOp(projected,side==='right'?-150:150,params);
 }
 assert(footprint.getArea()>=3000&&footprint.getArea()<=10000000,'分析面积须为 0.003–10 km²。');
 const b=envelope(footprint),bounds=[Math.floor(b[0]/10)*10,Math.floor(b[1]/10)*10,Math.ceil(b[2]/10)*10,Math.ceil(b[3]/10)*10];
 const nx=(bounds[2]-bounds[0])/10,ny=(bounds[3]-bounds[1])/10,n=nx*ny;
 assert(n<=200000,'范围外包矩形超过 20 km²，请拆分分析。');
 const xy=Array.from({length:n},(_,i)=>[bounds[0]+10*(i%nx+.5),bounds[3]-10*(Math.floor(i/nx)+.5)]);
 const locator=new IndexedPointInAreaLocator(footprint),area=Uint8Array.from(xy,p=>locator.locate(new Coordinate(...p))===0?1:0);
 return {geometry,projected,footprint,epsg,bounds,nx,ny,n,xy,area,years,months,threshold,maxGap,side,kind,inverse,title:String(payload.title||'自选区域').slice(0,60)};
}
function unitsFor(c,reference){
 const clip=Uint8Array.from(c.area,(v,i)=>v&&reference[i]!==6?1:0),units=[],masks=[];
 const serialize=g=>project(writer.write(g),c.inverse);
 if(c.kind==='line'){
  const count=Math.max(1,roundEven(c.projected.getLength()/120)),length=c.projected.getLength(),indexed=new LengthIndexedLine(c.projected);
  const lines=c.projected.getCoordinates(),lengths=[0];for(let k=1;k<lines.length;k++)lengths.push(lengths[k-1]+lines[k].distance(lines[k-1]));
  const near=c.xy.map(p=>{
   let best=Infinity,position=0;
   for(let k=1;k<lines.length;k++){
    const a=lines[k-1],b=lines[k],dx=b.x-a.x,dy=b.y-a.y,den=dx*dx+dy*dy;if(!den)continue;
    const t=Math.max(0,Math.min(1,((p[0]-a.x)*dx+(p[1]-a.y)*dy)/den));
    const d=Math.hypot(p[0]-a.x-t*dx,p[1]-a.y-t*dy);
    if(d<best){best=d;position=lengths[k-1]+t*Math.sqrt(den);}
   }
   return [best,Math.min(count-1,Math.floor(position/(length/count)))];
  });
  for(let k=0;k<count;k++){
   units.push({id:`L${String(k+1).padStart(2,'0')}`,name:`线路 ${String(k+1).padStart(2,'0')}`,geometry:serialize(indexed.extractLine(k*length/count,(k+1)*length/count))});
   masks.push(WIDTHS.map(w=>c.xy.flatMap((_,i)=>clip[i]&&near[i][1]===k&&near[i][0]<=w+1e-6?[i]:[])));
  }
  c.unitSize=length/count;
 }else{
  const step=Math.max(120,Math.ceil(Math.sqrt(c.projected.getArea()/100)/10)*10),[west,south,east,north]=envelope(c.projected);c.unitSize=step;
  for(let x=Math.floor(west/step)*step;x<east;x+=step)for(let y=Math.floor(south/step)*step;y<north;y+=step){
   const box=reader.read({type:'Polygon',coordinates:[[[x,y],[x+step,y],[x+step,y+step],[x,y+step],[x,y]]]});
   const cell=box.intersection(c.projected);if(cell.getArea()<100)continue;
   const cp=cell.getCentroid(),center=cell.contains(cp)?cp.getCoordinate():cell.getInteriorPoint().getCoordinate();
   const local=WIDTHS.map(w=>c.xy.flatMap((p,i)=>clip[i]&&Math.hypot(p[0]-center.x,p[1]-center.y)<=w+1e-6?[i]:[]));
   if(!local[2].length)continue;
   const id=String(units.length+1).padStart(3,'0');units.push({id:`G${id}`,name:`网格 ${id}`,geometry:serialize(cell),center:c.inverse([center.x,center.y])});masks.push(local);
   assert(units.length<=180,'网格超过 180 个，请拆分零散边界。');
  }
 }
 assert(units.length,'范围内没有可分析的陆地像元。');return {units,masks,clip};
}
export const code=(v,t)=>v==null?0:Number(v>t)-Number(v< -t);
export const quality=(n,total)=>n>=30&&total>0&&n/total>=.6;
export function classify(rows,t){
 const valid=rows.filter(r=>r.usable),lowWidths=rows.filter(r=>!r.usable).map(r=>r.width);
 const widthFlip=['single','median'].some(m=>{const cs=new Set(valid.map(r=>code(r[m][0],t)));return cs.has(-1)&&cs.has(1);});
 const classes=new Set(valid.flatMap(r=>['single','median'].map(m=>code(r[m][0],t))));
 const category=widthFlip?'跨阈值翻转':lowWidths.length?'覆盖不足':classes.size===1?({1:'稳定上升','-1':'稳定下降',0:'稳定接近零'})[[...classes][0]]:'设置敏感';
 return {category,lowWidths,widthFlip};
}
function triplet(a,b,indices){if(!indices.length)return [null,null,null];let av=0,bv=0;for(const i of indices){av+=a[i];bv+=b[i];}av/=indices.length;bv/=indices.length;return [bv-av,av,bv];}
function median(days,n){return Float32Array.from({length:n},(_,i)=>{const v=days.map(s=>s.ndvi[i]).filter(Number.isFinite).sort((a,b)=>a-b);return v.length<3?NaN:v.length%2?v[(v.length-1)/2]:(v[v.length/2-1]+v[v.length/2])/2;});}
const calendarDay=date=>Date.parse('2000'+date.slice(4)+'T00:00:00Z')/86400000;
export function calculate(c,scenes,sources,progress=()=>{}){
 const [before,after]=c.years,A=scenes[before],B=scenes[after];assert(A.length>=3&&B.length>=3,'至少一年少于 3 个观测日期，请扩大时间窗。');
 let best=-1,reference;for(const s of A){let n=0;for(let i=0;i<c.n;i++)if(c.area[i]&&[4,5,6].includes(s.scl[i]))n++;if(n>best){best=n;reference=s;}}
 const {units,masks,clip}=unitsFor(c,reference.scl),ma=median(A,c.n),mb=median(B,c.n);
 const med=Uint8Array.from(clip,(v,i)=>v&&Number.isFinite(ma[i])&&Number.isFinite(mb[i])?1:0);
 assert(med.some(Boolean),'两年均有至少 3 次有效观测的共同像元为零，请扩大时间窗。');
 const pairs=[];let candidatePairs=0;
 for(const a of A)for(const b of B){const gap=Math.abs(calendarDay(a.date)-calendarDay(b.date));if(gap>c.maxGap)continue;candidatePairs++;
  let n=0;for(let i=0;i<c.n;i++)if(med[i]&&Number.isFinite(a.ndvi[i])&&Number.isFinite(b.ndvi[i]))n++;
  if(n)pairs.push({a,b,gap,n});
 }
 assert(pairs.length,'没有符合日期匹配条件且具备共同像元的日期对。');assert(pairs.length<=500,'可比较日期对超过 500 组，请缩短时间窗。');
 pairs.sort((p,q)=>q.n-p.n||p.gap-q.gap||p.a.date.localeCompare(q.a.date)||p.b.date.localeCompare(q.b.date));
 const {a:oa,b:ob}=pairs[0],base=Uint8Array.from(med,(v,i)=>v&&Number.isFinite(oa.ndvi[i])&&Number.isFinite(ob.ndvi[i])?1:0);
 for(let u=0;u<units.length;u++){
  const buffers=masks[u].map((mask,j)=>{const take=mask.filter(i=>base[i]),common=take.length,total=mask.length;return {width:WIDTHS[j],total,common,coverage:total?100*common/total:0,usable:quality(common,total),single:triplet(oa.ndvi,ob.ndvi,take),median:triplet(ma,mb,take)};});
  Object.assign(units[u],{buffers},classify(buffers,c.threshold));
 }
 const comparisons=pairs.map(({a,b,gap},k)=>{
  const shared=Uint8Array.from(base,(v,i)=>v&&Number.isFinite(a.ndvi[i])&&Number.isFinite(b.ndvi[i])?1:0),perUnit={};
  for(let u=0;u<units.length;u++){
   const buffers=masks[u].map((mask,j)=>{const take=mask.filter(i=>shared[i]),common=take.length,total=mask.length;return {width:WIDTHS[j],total,common,coverage:total?100*common/total:0,usable:quality(common,total),original:triplet(oa.ndvi,ob.ndvi,take)[0],alternative:triplet(a.ndvi,b.ndvi,take)[0],median:triplet(ma,mb,take)[0]};});
   const valid=buffers.filter(r=>r.usable),cs=new Set(valid.map(r=>code(r.alternative,c.threshold)));
   perUnit[units[u].id]={buffers,flip:cs.has(-1)&&cs.has(1),dateSensitive:valid.some(r=>code(r.original,c.threshold)!==code(r.alternative,c.threshold)),eligible:valid.length>0};
  }
  if(k%10===0)progress(78+Math.floor(k/pairs.length*18),`日期敏感性 ${k+1}/${pairs.length}`);
  return {dates:[a.date,b.date],gap,sharedPixels:shared.reduce((a,b)=>a+b,0),units:perUnit};
 });
 for(const u of units){const rows=comparisons.map(p=>p.units[u.id]);u.dateSummary={eligiblePairs:rows.filter(r=>r.eligible).length,widthFlipPairs:rows.filter(r=>r.flip).length,changedPairs:rows.filter(r=>r.dateSensitive).length};}
 sources.referenceDate=reference.date;sources.observations=Object.fromEntries(c.years.map(y=>[y,scenes[y].map(s=>({date:s.date,validPixels:s.ndvi.reduce((v,x,i)=>v+(Number.isFinite(x)&&clip[i]?1:0),0),ids:s.ids}))]));
 return supplement({schema:1,version:VERSION,type:'analysis',title:c.title,years:c.years,months:c.months,widths:WIDTHS,threshold:c.threshold,kind:c.kind,geometry:c.geometry,units,originalDates:[oa.date,ob.date],sources,parameters:{epsg:c.epsg,bounds:c.bounds,unitSize:c.unitSize,side:c.side,coordinatePrecisionMetres:1e-6,distanceToleranceMetres:1e-6,minimumObservations:3,minimumPixels:30,minimumCoverage:.6,maxGap:c.maxGap,selectionRule:'共同有效像元最多，其次日历日期间隔最小；同日多瓦片拼接计一次观测'},dateAnalysis:{candidatePairs,availablePairs:pairs.length,pairs:comparisons},generatedAt:new Date().toISOString()},c,scenes,masks);
}
