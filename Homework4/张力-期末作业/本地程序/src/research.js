// Supplemental diagnostics. The six original comparisons are never overwritten.
export const quantile=(values,p)=>{const a=values.filter(Number.isFinite).sort((a,b)=>a-b);if(!a.length)return null;const t=(a.length-1)*p,k=Math.floor(t);return a[k]+(a[Math.ceil(t)]-a[k])*(t-k);};
const mean=a=>a.length?a.reduce((s,v)=>s+v,0)/a.length:null;
export function seasonal(days,n){
 const count=new Uint16Array(n),iqr=new Float32Array(n).fill(NaN),median=new Float32Array(n).fill(NaN);
 for(let i=0;i<n;i++){const v=days.map(s=>s.ndvi[i]).filter(Number.isFinite);count[i]=v.length;if(v.length>=3){median[i]=quantile(v,.5);iqr[i]=quantile(v,.75)-quantile(v,.25);}}
 return {count,iqr,median};
}
export function disjoint(masks){return masks.map((m,k)=>{const inner=new Set(k?masks[k-1]:[]);return m.filter(i=>!inner.has(i));});}
export function supplement(report,c,scenes,masks){
 const [A,B]=report.years.map(y=>scenes[y]),[qa,qb]=[A,B].map(s=>seasonal(s,c.n));
 const oa=A.find(s=>s.date===report.originalDates[0]),ob=B.find(s=>s.date===report.originalDates[1]);
 if(!oa||!ob)throw Error('补充分析缺少原选日期影像。');
 const valid=i=>Number.isFinite(qa.median[i])&&Number.isFinite(qb.median[i])&&Number.isFinite(oa.ndvi[i])&&Number.isFinite(ob.ndvi[i]);
 const stats=(mask,a,b,keep=valid)=>{const take=mask.filter(i=>keep(i)&&Number.isFinite(a.ndvi[i])&&Number.isFinite(b.ndvi[i]));const n=take.length,total=mask.length;return {total,common:n,coverage:total?100*n/total:0,usable:n>=30&&n/total>=.6,single:n?[mean(take.map(i=>b.ndvi[i]-a.ndvi[i])),mean(take.map(i=>a.ndvi[i])),mean(take.map(i=>b.ndvi[i]))]:[null,null,null],median:n?[mean(take.map(i=>qb.median[i]-qa.median[i])),mean(take.map(i=>qa.median[i])),mean(take.map(i=>qb.median[i]))]:[null,null,null]};};
 report.research={schema:1,grid:{bounds:c.bounds,nx:c.nx,ny:c.ny,epsg:c.epsg},support:'与原六组相同的两年单景和两年中位数共同有效像元；分带仅拆分原累计范围',qualityDefinition:'观测次数和日期分布以候选陆地像元统计；平均季内IQR以原六组共同像元统计，至少3次观测；IQR不是置信区间',reviewDefinition:'影像桌面复核与外部独立核查分开记录；未填写独立来源不视为已验证'};
 report.units.forEach((u,k)=>{
  const rings=disjoint(masks[k]);
  u.research={masks:masks[k],bands:rings.map((m,j)=>({from:j*50,to:(j+1)*50,...stats(m,oa,ob)})),quality:masks[k].map((mask,j)=>({width:(j+1)*50,years:report.years.map((year,t)=>{const q=t?qb:qa,days=t?B:A,counts=mask.map(i=>q.count[i]),take=mask.filter(valid);return {year,pixels:mask.length,countMin:counts.length?Math.min(...counts):null,countMedian:quantile(counts,.5),countMax:counts.length?Math.max(...counts):null,atLeastThree:counts.filter(n=>n>=3).length,common:take.length,meanIQR:mean(take.map(i=>q.iqr[i])),dates:days.map(s=>({date:s.date,validPixels:mask.filter(i=>Number.isFinite(s.ndvi[i])).length,ids:s.ids}))};})})),dateBands:report.dateAnalysis.pairs.map(p=>{const a=A.find(s=>s.date===p.dates[0]),b=B.find(s=>s.date===p.dates[1]);return rings.map((m,j)=>{const v=stats(m,a,b);const keep=i=>valid(i)&&Number.isFinite(a.ndvi[i])&&Number.isFinite(b.ndvi[i]);return {from:j*50,to:(j+1)*50,...v,original:stats(m,oa,ob,keep).single[0]};});}),review:{status:'待独立核查',source:'',sourceDate:'',observation:'',conclusion:'',selectionReason:u.widthFlip?'跨阈值翻转':u.lowWidths.length?'覆盖不足':u.dateSummary.widthFlipPairs?'换日期翻转':u.dateSummary.changedPairs?'日期敏感':u.category}};
 });
 return report;
}
