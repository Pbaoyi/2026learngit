const fs=require('node:fs'),zlib=require('node:zlib'),path=require('node:path');
const dir=process.argv[2]||'.',read=f=>fs.readFileSync(path.join(dir,f)),report=JSON.parse(read('demo.json')),meta=JSON.parse(read('jinji-observations.json')),N=meta.nx*meta.ny,raw=zlib.gunzipSync(read('jinji-observations.bin.gz'));
const scenes=Object.fromEntries(meta.scenes.map(({date},k)=>[date,new Float32Array(raw.buffer,raw.byteOffset+k*5*N,N)]));
const [a,b]=report.originalDates.map(x=>scenes[x]);
function season(y){const arr=Object.keys(scenes).filter(d=>d.startsWith(y+'-')).map(d=>scenes[d]);return Float32Array.from({length:N},(_,i)=>{const x=arr.map(s=>s[i]).filter(Number.isFinite).sort((x,y)=>x-y),n=x.length;return n<3?NaN:(x[(n-1)>>1]+x[n>>1])/2;});}
const [m,n]=report.years.map(season);
const avg=(arr,I)=>I.length?I.reduce((s,i)=>s+arr[i],0)/I.length:NaN;
const fmt=x=>Number.isFinite(x)?x.toFixed(6):'';
const out=[['岸段','累计宽度_m','候选陆地像元','原共同有效像元','原覆盖率_pct','原质量达标','2024原选均值','2025原选均值','原选变化','2024夏季中位数的空间均值','2025夏季中位数的空间均值','夏季中位数变化','试算阈值','2024达阈值数','2025达阈值数','两年都达阈值数','低转高数','高转低数','两年均低数','2024达阈值占比_pct','2025达阈值占比_pct','占比变化_百分点','固定2024达阈值位置的夏季平均变化','固定样本少于30']];let maxErr=0;
for(const u of report.units)for(const [k,r] of u.buffers.entries()){
 const mask=u.research.masks[k],I=mask.filter(i=>[a[i],b[i],m[i],n[i]].every(Number.isFinite)),A=avg(a,I),B=avg(b,I),M=avg(m,I),P=avg(n,I);
 if(I.length!==r.common||mask.length!==r.total)throw Error('Mismatch '+u.id+' '+I.length+' '+r.common);
 if(I.length)maxErr=Math.max(maxErr,Math.abs(B-A-r.single[0]),Math.abs(P-M-r.median[0]));
 for(const t of [0.2,0.3,0.4]){
 const fixed=I.filter(i=>m[i]>=t),both=fixed.filter(i=>n[i]>=t).length,hi=fixed.length,hj=I.filter(i=>n[i]>=t).length;
 const row=[u.id,r.width,r.total,I.length,fmt(I.length/r.total*100),r.usable?'是':'否',...[A,B,B-A,M,P,P-M].map(fmt),t,hi,hj,both,hj-both,hi-both,I.length-hi-hj+both,...[hi*100/I.length,hj*100/I.length,(hj-hi)*100/I.length,avg(n,fixed)-avg(m,fixed)].map(fmt),hi<30?'是':'否'];out.push(row);
 if(u.id==='S03'||u.id==='S04'&&t===.3)console.log(row.join(','));
 }}
console.log('max error',maxErr);
if(maxErr>1e-6)throw Error('Check original results');
if(process.argv[3])fs.writeFileSync(process.argv[3],'\ufeff'+out.map(r=>r.join(',')).join('\r\n')+'\r\n');
