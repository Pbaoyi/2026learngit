const fs=require('node:fs'),zlib=require('node:zlib'),path=require('node:path');
const dir=process.argv[2]||'.',read=f=>fs.readFileSync(path.join(dir,f)),report=JSON.parse(read('demo.json')),meta=JSON.parse(read('jinji-observations.json')),N=meta.nx*meta.ny,raw=zlib.gunzipSync(read('jinji-observations.bin.gz'));
const scenes=Object.fromEntries(meta.scenes.map(({date},k)=>[date,new Float32Array(raw.buffer,raw.byteOffset+k*5*N,N)]));
const [a,b]=report.originalDates.map(x=>scenes[x]);
function season(y){const arr=Object.keys(scenes).filter(d=>d.startsWith(y+'-')).map(d=>scenes[d]);return Float32Array.from({length:N},(_,i)=>{const x=arr.map(s=>s[i]).filter(Number.isFinite).sort((x,y)=>x-y),n=x.length;return n<3?NaN:(x[(n-1)>>1]+x[n>>1])/2;});}
const [m,n]=report.years.map(season);
const avg=(arr,I)=>I.length?I.reduce((s,i)=>s+arr[i],0)/I.length:NaN;
const fmt=x=>Number.isFinite(x)?x.toFixed(6):'';
const dates=Object.keys(scenes),years=report.years,perY=years.map(y=>dates.filter(d=>d.startsWith(y+'-'))),counts=perY.map(D=>Uint8Array.from({length:N},(_,i)=>D.filter(d=>Number.isFinite(scenes[d][i])).length));
const ok=(I,w)=>I.length>=30&&I.length>=.6*w;
const cats=x=>x>.03?1:x<-.03?-1:0;
const rows=[];
for(const u of report.units)for(const [k,r] of u.buffers.entries()){
 const mask=u.research.masks[k],I=mask.filter(i=>[a[i],b[i],m[i],n[i]].every(Number.isFinite)),all=mask.filter(i=>[m[i],n[i]].every(Number.isFinite)),four=I.filter(i=>counts[0][i]>=4&&counts[1][i]>=4);
 const pairs=report.dateAnalysis.pairs.filter(p=>p.units[u.id].buffers[k].usable);
 const F=pairs.length===0?[]:I.filter(i=>pairs.every(p=>p.dates.every(d=>Number.isFinite(scenes[d][i]))));
 const v=pairs.map(p=>avg(scenes[p.dates[1]],F)-avg(scenes[p.dates[0]],F));
 rows.push({u:u.id,r,I,all,four,pairs,F,v});
}
const dropped=new Map();
for(const D of perY)for(const d of D) {
 const days=D.filter(x=>x!==d).map(x=>scenes[x]);
 dropped.set(d,Float32Array.from({length:N},(_,i)=>{const x=days.map(s=>s[i]).filter(Number.isFinite).sort((x,y)=>x-y),n=x.length;return n<3?NaN:(x[(n-1)>>1]+x[n>>1])/2;}))
}
const out=[['岸段','宽度m','候选数','原共同数','原覆盖达标','原单景变化','原夏季变化','留一固定像元数','留一覆盖率pct','留一覆盖达标','固定样本未删日变化','2024有贡献日期数','2025有贡献日期数','删日后最小值','移除哪日得最小值','删日后最大值','移除哪日得最大值','含未删日的分类','含未删日最小值','含未删日最大值','单景合格日期对含原选','单景全部对交集数','单景交集达标且至少两对','单景交集最小值','单景交集最大值']];
const jointTable=[['岸段','宽度m','合格单景对数含原选','统一固定像元数','覆盖率pct','样本达标且至少两对','单景最小','单景最大','单景分类','夏季未删日值','夏季含未删日最小','夏季含未删日最大','夏季分类']];
const pairTable=[['岸段','宽度m','前期日期','后期日期','类别','原逐对共同数','原逐对覆盖达标','原逐对替换变化','共同固定位置数','全对交集达标且至少两对','全对固定像元上的单景变化','两种方法统一像元数','两种方法统一位置的单景变化']];
const detail=[['岸段','宽度m','删除日期','删去该日期涉及像元数','固定样本像元数','变化','固定样本达标']], summary=[];
for(const {u,r,I,all,four:K,pairs,F,v} of rows){
 if(I.length!==r.common||I.length&&Math.abs(avg(n,I)-avg(m,I)-r.median[0])>1e-6)throw Error(u);
 const joint=F.filter(i=>counts[0][i]>=4&&counts[1][i]>=4);
 const vals=pairs.map(p=>avg(scenes[p.dates[1]],joint)-avg(scenes[p.dates[0]],joint));
 const drops=perY.flatMap((D,k)=>D.filter(d=>joint.some(i=>Number.isFinite(scenes[d][i]))).map(d=>k?avg(dropped.get(d),joint)-avg(m,joint):avg(n,joint)-avg(dropped.get(d),joint)));
 const mid=avg(n,joint)-avg(m,joint);
 const check=v=>Math.min(...v)<-.03&&Math.max(...v)>.03?'跨正负阈值':Math.min(...v)>.03?'均上升':Math.max(...v)<-.03?'均下降':Math.min(...v)>=-.03&&Math.max(...v)<=.03?'均在带内':'跨单侧阈值';
 const pass=ok(joint,r.total)&&pairs.length>=2;
 const vv=[mid,...drops];
 jointTable.push([u,r.width,pairs.length,joint.length,fmt(joint.length*100/r.total),pass?'是':'否',fmt(Math.min(...vals)),fmt(Math.max(...vals)),pass?check(vals):'',fmt(mid),fmt(Math.min(...vv)),fmt(Math.max(...vv)),pass?check(vv):'']);
 const M=avg(m,K),Y=avg(n,K),base=Y-M,good=ok(K,r.total),ny=[0,0],loo=[];
 const yn=t=>t?'是':'否';
 for(const [k,D] of perY.entries())for(const d of D){
   const cnt=K.filter(i=>Number.isFinite(scenes[d][i])).length;
   if(!cnt)continue;
   ny[k]++;
   const delta=k?avg(dropped.get(d),K)-M:Y-avg(dropped.get(d),K);
   if(!Number.isFinite(delta))throw Error('invalid');
   detail.push([u,r.width,d,cnt,K.length,fmt(delta),yn(good)]);
   loo.push([delta,d]);
 }
 loo.sort((a,b)=>a[0]-b[0]);const [lo,ld]=loo[0]||[NaN,''],[hi,hd]=loo.at(-1)||[NaN,''];
 const small=Math.min(lo,base),big=Math.max(hi,base);
 const label=!good?'样本不足':small>.03?'均上升':big<-.03?'均下降':small>=-.03&&big<=.03?'均在带内':small<-.03&&big>.03?'跨正负阈值':'跨单侧阈值';
 for(const p of report.dateAnalysis.pairs){
 const b=p.units[u].buffers[r.width/50-1],j=pairs.indexOf(p);
 pairTable.push([u,r.width,...p.dates,p.dates.join()===report.originalDates.join()?'原选':'替换',b.common,yn(b.usable),b.alternative==null?'':fmt(b.alternative),F.length,yn(ok(F,r.total)&&pairs.length>=2),j>=0?fmt(v[j]):'',j>=0?joint.length:'',j>=0?fmt(vals[j]):'']);
 }
 const ff=x=>x==null?'':fmt(x);
 out.push([u,r.width,r.total,I.length,yn(r.usable),ff(r.single[0]),ff(r.median[0]),K.length,fmt(100*K.length/r.total),yn(good),fmt(base),...ny,fmt(lo),ld,fmt(hi),hd,label,fmt(small),fmt(big),pairs.length,F.length,yn(ok(F,r.total)&&pairs.length>=2),fmt(Math.min(...v)),fmt(Math.max(...v))]);
 summary.push({u,w:r.width,small,big,label,good,med:r.median[0]});
 if(good)console.log(u,r.width,fmt(r.median[0]),fmt(base),fmt(small),fmt(big),label,ld,hd,ny.join('/'));
}
for(const label of new Set(summary.map(s=>s.label)))console.log(label,summary.filter(s=>s.label===label).length);
for(const t of [.02,.03,.05]) {const R=rows.filter(q=>q.r.usable);console.log('t,original,up,near,down',t,R.filter(q=>q.r.median[0]>t).length,R.filter(q=>Math.abs(q.r.median[0])<=t).length,R.filter(q=>q.r.median[0]<-t).length)}
console.log('same sign positive',summary.filter(s=>s.good&&s.small>0).length,'negative',summary.filter(s=>s.good&&s.big<0).length);
console.log('only above zero, cross threshold',summary.filter(s=>s.good&&s.label==='跨单侧阈值'&&s.small>0).length);
if(process.argv[3])for(const [name,data] of [['结果汇总',out],['逐日复算',detail],['单景日期对',pairTable],['两种方法同位置对照',jointTable]])fs.writeFileSync(path.join(process.argv[3],name+'.csv'),'\ufeff'+data.map(r=>r.join(',')).join('\r\n')+'\r\n');
