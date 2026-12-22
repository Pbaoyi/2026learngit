// The two diagnostics share the analyst's manual exclusions but use distinct temporal samples.
function attachReviewLab({e,r,u,masks,id,box,reasonList,getRemoved,applyMask,isDrawing,selected,selectedDates}){
 const s=e.screen, [m,n]=s.seasonal, [a,b]=s.original, t=r.threshold;
 const orig=i=>[m[i],n[i],a[i],b[i]].every(Number.isFinite);
 const byDate=new Map(s.days.flat().map(day=>[day.date,day.ndvi]));
 const sample=(arr,I)=>I.length?I.reduce((v,i)=>v+arr[i],0)/I.length:null;
 const delta=(a,b,I)=>I.length?sample(b,I)-sample(a,I):null;
 const quality=(count,total)=>count>=30&&count>=.60*total;
 const show=x=>x==null?'—':(x>0?'+':'')+x.toFixed(Math.abs(Math.abs(x)-t)<.00005?6:4);
 const fmtRange=z=>z.length?show(Math.min(...z))+' 至 '+show(Math.max(...z)):'—';
 const pct=(m,n)=>n?(100*m/n).toFixed(1)+'%':'—';
 const classify=values=>{
   const min=Math.min(...values),max=Math.max(...values);
   if(min>t)return '均上升';
   if(max< -t)return '均下降';
   if(min< -t&&max>t)return '跨正负阈值';
   if(min>=-t&&max<=t)return '均在带内';
   return '跨单侧阈值';
 };
 const wrap=id('body'),work=document.createElement('div');work.id='vm-work';
 while(wrap.firstChild)work.append(wrap.firstChild);
 wrap.innerHTML=`<div class="vm-nav"><button data-vm="work" aria-pressed="true">影像与圈选</button><button data-vm="veg" aria-pressed="false">植被阈值</button><button data-vm="test" aria-pressed="false">逐日剔除</button><span class="vm-small" id="vm-state"></span></div>
 <section id="vm-lab" hidden><div id="vm-controls" class="vm-bar">
 <label id="vm-cutlabel">基期植被阈值<select id="vm-cut"><option>0.20</option><option selected>0.30</option><option>0.40</option></select></label>
 <label id="vm-distlabel">展开明细<select id="vm-dist">${[50,100,150].map(x=>'<option value="'+x+'" '+(x===selected?'selected':'')+'>'+x+' m</option>').join('')}</select></label>
 <button id="vm-labcsv" class="primary">导出本页 CSV</button></div><div id="vm-content"></div></section>`;
 wrap.append(work);
 const actions=work.querySelector('.vm-actions');
 actions.insertAdjacentHTML('afterbegin','<button id="vm-read" class="secondary">导入排除区</button><input hidden id="vm-file" type="file" accept=".geojson,.json">');
 id('read').onclick=()=>{if(isDrawing()){id('msg').textContent='请先完成或撤销圈选。';return}id('file').click()};
 id('file').onchange=async ev=>{
   const f=ev.target.files[0];if(!f)return;ev.target.value='';
   const msg=id('msg');
   try{
     if(f.size>4000000)throw Error();
     const json=JSON.parse(await f.text());
     if(!work.isConnected)return;
     const local=new Map(s.globalIdx.map((g,i)=>[g,i])),next=new Map(getRemoved());
     if(json.type!=='FeatureCollection'||!json.features.length)throw Error();
     for(const feature of json.features){
       const p=feature.properties,i=local.get(p.gridIndex);
       if(p.unit!==u.id||!e.candidate[i]||!reasonList.includes(p.reason)||feature.geometry.type!=='Polygon')throw Error();
       if(p.years&&String(p.years)!==String(r.years))throw Error();
       const [x,y]=[i%e.nx,Math.floor(i/e.nx)],ring=feature.geometry.coordinates[0];
       const want=[[x,y],[x,y+1],[x+1,y+1],[x+1,y],[x,y]].map(pt=>s.toLonLat(...pt));
       if(ring.length!==5||!want.every((pt,k)=>pt.every((v,j)=>Number.isFinite(ring[k][j])&&Math.abs(v-ring[k][j])<1e-7)))throw Error();
       next.set(i,p.reason);
     }
     applyMask(next);
   }catch{msg.textContent='未导入。请选择本工具为当前单元导出的排除区 GeoJSON，并核对年份与网格。'}
 };
 let tab='work',csv=[],diagnostics;
 const table=(head,rows)=>'<div class="vm-table"><table><thead><tr>'+head.map(x=>'<th>'+x+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(x=>'<td>'+x+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
 const note=msg=>'<p class="vm-small">'+msg+'</p>';
 const alert=msg=>'<span class="vm-warn">'+msg+'</span>';
 const info=()=>note('对比 '+esc(r.years.join(' → '))+' 年 '+esc(r.months.join('–'))+' 月。沿用手动排除位置，复核原六组。切换单景日期不会改变这里的样本规则。');
 function vegetation(){
   const th=+id('cut').value;
   csv=[['单元','年份','月份','宽度m','阈值','手动排除','候选数','筛后共同有效格数','时段中位数变化','基期达标数','后期达标数','低转高','高转低','占比变化百分点','固定基期变化','提示']];
   const results=masks.map((mask,j)=>{
     const keep=mask.filter(i=>!getRemoved().has(i)),I=keep.filter(orig),A=I.filter(i=>m[i]>=th),B=I.filter(i=>n[i]>=th),both=A.filter(i=>n[i]>=th).length;
     const p=I.length?100*(B.length-A.length)/I.length:null,avg=delta(m,n,I),val=delta(m,n,A);
     const status=!quality(I.length,keep.length)?'共同样本不足':A.length<30?'基期少于30格':'可供复核';
     csv.push([u.id,r.years.join('/'),r.months.join('-'),(j+1)*50,th,mask.length-keep.length,keep.length,I.length,avg,A.length,B.length,B.length-both,A.length-both,p,val,status]);
     return [(j+1)*50+' m',I.length+' / '+keep.length,show(avg),A.length+' → '+B.length,show(val),p==null?'—':(p>0?'+':'')+p.toFixed(2),status==='可供复核'?status:alert(status)];
   });
   id('content').innerHTML=info()+'<h3>同一片陆地，筛出基期高绿度像元后有什么变化？</h3>'+
    note('用每年逐像元的时段中位数筛选。固定基期达到阈值的位置追踪到后期，即使后期低于阈值也保留。')+
    table(['累计宽度','共同 / 候选','全部 Δ','达阈值格数（前 → 后）','固定基期 Δ','占比差（百分点）','样本提示'],results)+
    '<h3>哪些格子跨过了阈值？</h3>'+table(['累计宽度','基期占比','后期占比','低转高','高转低','两年都高','两年都低'],csv.slice(1).map(z=>[z[3]+' m',pct(z[9],z[7]),pct(z[10],z[7]),z[11],z[12],z[9]-z[12],z[7]-z[9]-z[11]]))+
    note('占比的分母是同一批共同有效像元。高低按 ≥ '+th.toFixed(2)+' 或低于该值划分。该参数用于筛选疑似植被，变化分级仍采用 ±'+t+'。低转高或高转低只能说明跨过阈值。基期选样有偏差风险，需结合独立影像复核。');
 }
 function compare(mask,j){
   const keep=mask.filter(i=>!getRemoved().has(i));
   const pairs=r.dateAnalysis.pairs.filter(p=>p.units[u.id].buffers[j].usable);
   const pairDays=[...new Set(pairs.flatMap(p=>p.dates))];
   const I=pairs.length?keep.filter(i=>orig(i)&&e.images.every(o=>o.count[i]>=4)&&pairDays.every(d=>Number.isFinite(byDate.get(d)?.[i]))):[];
   const ok=quality(I.length,keep.length)&&pairs.length>=2;
   const values=pairs.map(p=>({key:p.dates.join(' / '),v:delta(...p.dates.map(d=>byDate.get(d)),I)}));
   const base=delta(m,n,I),tests=[];
   if(I.length)for(const [k,D] of s.days.entries()){
     const offsets=D.map(()=>0),hits=D.map(()=>0);
     for(const i of I){
       const sorted=D.map((day,h)=>[day.ndvi[i],h]).filter(x=>Number.isFinite(x[0])).sort((x,y)=>x[0]-y[0]);
       const a=Math.floor((sorted.length-2)/2),b=Math.floor((sorted.length-1)/2);
       sorted.forEach(([,h],pos)=>{
         const med=Math.fround((sorted[a+(pos<=a?1:0)][0]+sorted[b+(pos<=b?1:0)][0])/2);
         offsets[h]+=(k?1:-1)*(med-s.seasonal[k][i]);hits[h]++;
       });
     }
     D.forEach(({date},h)=>{if(hits[h])tests.push({key:date,v:base+offsets[h]/I.length,hits:hits[h]})});
   }
   const singles=I.length?values.map(v=>v.v):[],medians=I.length?[base,...tests.map(v=>v.v)]:[];
   const c1=ok?classify(singles):'证据不足',c2=ok?classify(medians):'证据不足';
   return {I,keep,pairs,ok,values,tests,base,singles,medians,c1,c2};
 }
 function showTest(){
   if(!diagnostics)diagnostics=masks.map(compare);
   const rows=[],k=+id('dist').value/50-1;
   csv=[['单元','年份','月份','宽度m','手动排除','候选数','统一格数','合格日期对数','判断阈值','单景分类','时段分类','项目','日期','当日有贡献像元','变化']];
   diagnostics.forEach((q,j)=>{
     const common=[u.id,r.years.join('/'),r.months.join('-'),(j+1)*50,masks[j].length-q.keep.length,q.keep.length,q.I.length,q.pairs.length,t,q.c1,q.c2];
     rows.push([(j+1)*50+' m',q.I.length+' / '+q.keep.length,q.pairs.length,fmtRange(q.singles),q.ok?q.c1:alert(q.c1),fmtRange(q.medians),q.ok?q.c2:alert(q.c2)]);
     for(const v of q.values)csv.push([...common,'单景',v.key,q.I.length,v.v]);
     csv.push([...common,'时段未删日','',q.I.length,q.base]);
     for(const v of q.tests)csv.push([...common,'逐日剔除',v.key,v.hits,v.v]);
   });
   const q=diagnostics[k];
   const ds=q.tests.slice().sort((a,b)=>a.v-b.v);
   const label=q.ok?(Math.min(...q.medians)>0?'所有复算值均为正。':Math.max(...q.medians)<0?'所有复算值均为负。':'复算值触及或跨过零。'):'';
   const ends=q.ok?'最低值对应去掉 '+esc(ds[0].key)+'，最高值对应去掉 '+esc(ds.at(-1).key)+'。':'固定样本不足或合格日期对少于两组，数值仅供追查。';
   id('content').innerHTML=info()+'<h3>换一对单景，或者少用一天，变化判断还成立吗？</h3>'+
   note('每个宽度取全部原合格日期对的共同位置，每年每格至少 4 次有效观测。逐次去掉一个观测日，其余位置不变。时段范围含未删日结果。')+
   table(['累计宽度','统一 / 候选','日期对','单景范围','单景判断','时段中位数范围','时段判断'],rows)+
   note('依据 ±'+t+' 进行描述性分级。统一样本需 ≥ 30 格且覆盖 ≥ 60%。区间是复算极值，不能解释为置信区间。')+
   '<h3>'+id('dist').value+' m 逐日明细　未删日 '+show(q.base)+'</h3>'+note(label+ends)+
   '<div class="vm-two">'+table(['单景日期对','ΔNDVI'],q.values.map(x=>[esc(x.key),show(x.v)]))+table(['剔除日期','当日贡献格数','复算 ΔNDVI'],q.tests.map(x=>[esc(x.key),x.hits,show(x.v)]))+'</div>';
 }
 function display(){
   if(tab==='work')return;
   id('cutlabel').style.display=tab==='veg'?'flex':'none';
   id('distlabel').style.display=tab==='test'?'flex':'none';
   (tab==='veg'?vegetation:showTest)();
 }
 for(const btn of wrap.querySelectorAll('[data-vm]'))btn.onclick=()=>{
   if(isDrawing()){id('msg').textContent='请先完成或撤销圈选，再切换复核页。';return}
   tab=btn.dataset.vm;
   for(const x of wrap.querySelectorAll('[data-vm]'))x.setAttribute('aria-pressed',x===btn);
   work.hidden=tab!=='work';id('lab').hidden=tab==='work';box.scrollTop=0;display();
 };
 id('cut').onchange=display;id('dist').onchange=display;
 id('labcsv').onclick=()=>{
   const quote=v=>{let s=String(v??'');if(typeof v==='string'&&/^[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'};
   download(u.id+'-'+(tab==='veg'?'植被阈值'+id('cut').value:'逐日剔除')+'.csv','\ufeff'+csv.map(row=>row.map(quote).join(',')).join('\r\n'),'text/csv;charset=utf-8')
 };
 return ()=>{diagnostics=null;id('state').textContent='本单元已排除 '+getRemoved().size+' 格';display()};
}
