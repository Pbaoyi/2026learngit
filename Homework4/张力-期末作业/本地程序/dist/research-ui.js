let researchTab='bands',evidenceTicket=0;
const SCL_LABELS={0:'无数据(0)',1:'饱和/异常(1)',2:'暗色地形(2)',3:'云影(3)',4:'植被(4)',5:'非植被(5)',6:'水体(6)',7:'未分类(7)',8:'中概率云(8)',9:'高概率云(9)',10:'薄卷云(10)',11:'冰雪(11)'};
const RING_COLORS=['#d9a420','#1d8a8a','#38668f'];

function ndviColor(v){
 if(!Number.isFinite(v))return null;
 const stops=[[-0.1,[135,112,88]],[0.05,[198,184,136]],[0.2,[212,226,148]],[0.45,[96,174,102]],[0.75,[20,104,64]]];
 if(v<=stops[0][0])return stops[0][1];
 for(let i=1;i<stops.length;i++){
  if(v<=stops[i][0]){
   const t=(v-stops[i-1][0])/(stops[i][0]-stops[i-1][0]);
   return stops[i-1][1].map((a,k)=>Math.round(a+(stops[i][1][k]-a)*t));
  }
 }
 return stops[stops.length-1][1];
}

function diffColor(d){
 if(!Number.isFinite(d))return null;
 const t=Math.max(-1,Math.min(1,d/0.12));
 const zero=[244,242,234],neg=[178,78,57],pos=[25,112,82];
 const target=t<0?neg:pos,w=Math.abs(t);
 return zero.map((z,k)=>Math.round(z+(target[k]-z)*w));
}

function researchPanel(u){
 if(!u.research)return '<p class="rule-note">此历史结果尚未包含补充诊断，请重新分析。</p>';
 let h='<section class="research-panel"><h3>进一步核查</h3><div class="research-tabs">'+[['bands','空间分带'],['quality','观测质量'],['review','核查记录']].map(([key,title])=>`<button class="secondary" data-research="${key}" aria-pressed="${researchTab===key}">${title}</button>`).join('')+'</div>';
 if(researchTab==='bands'){
  const rows=view==='dates'?u.research.dateBands[pairIndex]:u.research.bands;
  h+=`<p>互不重叠的 0–50、50–100、100–150 m 距离带。${report.kind==='line'?'按离线路的距离划分。':'按离网格代表点的距离划分，并裁剪到研究区。'} ${view==='dates'?'当前替换日期；原选值在同一组共同像元上复算。':'原选日期；各带按共同像元数加权，可精确还原累计范围均值。'}</p><div class="table-wrap"><table><thead><tr><th>距离带</th>${view==='dates'?'<th>原选 Δ</th>':''}<th>${view==='dates'?'替换':'单景'} Δ</th><th>中位数 Δ</th><th>共同/候选</th></tr></thead><tbody>${rows.map((r,idx)=>`<tr><th><i class="ring-dot" style="background:${RING_COLORS[idx]||'#38668f'}"></i>${r.from}–${r.to} m</th>${view==='dates'?`<td>${fmt(r.original)}</td>`:''}<td class="${tone(r.single[0],r.usable)}">${fmt(r.single[0])}</td><td class="${tone(r.median[0],r.usable)}">${fmt(r.median[0])}</td><td>${r.common}/${r.total}<br>${r.coverage.toFixed(1)}%${r.usable?'':' · 不足'}</td></tr>`).join('')}</tbody></table></div><p class="rule-note">每带分别检查 ≥30 像元、≥60% 覆盖。灰色结果保留数值，不作合格方向判断。分带不重叠不等于统计独立。</p>`;
 }else if(researchTab==='quality'){
  const q=u.research.quality.find(q=>q.width===width);
  h+=`<p>${width} m 候选陆地范围的有效观测次数；日期列表统计各景有效像元。季内 IQR 反映季内观测波动，不是统计置信区间。</p>`;
  for(const y of q.years){
   const pct3=y.pixels?(100*y.atLeastThree/y.pixels).toFixed(1):'0.0';
   h+=`<div class="quality-card"><h4>${y.year} 年</h4><p>有效次数：<b>${y.countMin??'—'}–${y.countMax??'—'}</b>（中位数 <b>${y.countMedian??'—'}</b>）<br>至少 3 次观测：<b>${y.atLeastThree}/${y.pixels}</b> 像元（${pct3}%）<br>原六组共同像元平均季内 IQR：<b>${y.meanIQR==null?'—':y.meanIQR.toFixed(3)}</b>（${y.common} 像元）</p><details><summary>展开 ${y.dates.length} 个观测日期分布</summary><table><thead><tr><th>日期</th><th>有效像元</th><th>占候选比例</th></tr></thead><tbody>${y.dates.map(d=>`<tr><th>${d.date}</th><td>${d.validPixels}</td><td>${y.pixels?(100*d.validPixels/y.pixels).toFixed(1):'—'}%</td></tr>`).join('')}</tbody></table></details></div>`;
  }
 }else{
  const v=u.research.review;
  const hasUserEdit=Boolean(v.source||v.sourceDate||v.observation||v.conclusion);
  if(v.deskReview){
   h+=`<details open class="desk-review"><summary>已完成的桌面复核（${esc(v.deskReview.dates.join(' / '))}）</summary>${v.deskReview.location?`<p class="desk-loc"><strong>岸段位置：</strong>${esc(v.deskReview.location)}</p>`:''}<p>${esc(v.deskReview.summary)}</p><p>${esc(v.deskReview.interpretation)}</p>${(v.deskReview.sources||[]).map(s=>`<div class="desk-source"><a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a><br><span>${esc(s.finding)}</span><br><small>${esc(s.match)} · ${esc(s.access)}</small></div>`).join('')}</details>`;
  }
  h+=`<p>选取原因：<strong>${esc(v.selectionReason)}</strong>。先通过影像证据复核卫星观测，再补充独立的高分影像、现场照片或施工养护资料。</p><p><span class="badge">${esc(v.status)}</span>${v.recordedAt?` <small class="muted-inline">更新于 ${esc(v.recordedAt.slice(0,16).replace('T',' '))}</small>`:''}</p><label for="review-source">外部资料来源 / 链接</label><input id="review-source" value="${esc(v.source)}" placeholder="资料名称及可追溯链接"><label for="review-date">资料对应日期</label><input id="review-date" type="date" value="${esc(v.sourceDate)}"><label for="review-observation">可直接观察到的现象</label><textarea id="review-observation" rows="3" placeholder="记录同期高分影像、现场踏勘或施工范围记录中的可见现象">${esc(v.observation)}</textarea><label for="review-conclusion">与遥感线索的关系</label><textarea id="review-conclusion" rows="3" placeholder="支持、存疑或仍无法判断，并说明空间与时间匹配依据">${esc(v.conclusion)}</textarea><div class="review-buttons"><button id="save-review" type="button" class="secondary">保存核查记录</button>${report.type==='demo'&&hasUserEdit?'<button id="reset-review" type="button" class="quiet">清空自填记录</button>':''}</div><p class="rule-note">同一批 Sentinel-2 影像的目视检查属于桌面复核，不计作独立验证。记录独立保存在当前浏览器（不会覆盖上次自选区域分析）；导出 JSON 可完整留存与跨设备导入。</p>`;
  if(report.type==='demo')h+=`<details><summary>典型案例筛选清单（${reviewCases().length} 处）</summary><p>纳入 S02、S03、城市广场 S04，并补充各存在结果类别中编号最前的一处；属于目的性选例，不用于估计普遍发生率。</p>${reviewCases().map(x=>`<button type="button" class="text-button" data-review-case="${esc(x.id)}">${esc(x.name||x.id)} · ${esc(x.research.review.selectionReason)} · ${esc(x.research.review.status)}</button><br>`).join('')}</details>`;
 }
 return h+`<div class="research-actions"><button class="primary" id="open-evidence">查看当前日期的影像证据</button><button class="secondary" id="research-csv">导出补充统计</button></div></section>`;
}

function reviewCases(){
 const result=report.units.filter(u=>['S02','S03','S04'].includes(u.id));
 for(const key of ['稳定下降','稳定上升','稳定接近零','设置敏感','覆盖不足']){
  const u=report.units.find(u=>u.category===key);
  if(u&&!result.includes(u))result.push(u);
 }
 return result;
}

function bindResearch(){
 document.querySelectorAll('[data-research]').forEach(b=>b.onclick=()=>{researchTab=b.dataset.research;render();});
 document.querySelectorAll('[data-review-case]').forEach(b=>b.onclick=()=>{unitId=b.dataset.reviewCase;render();});
 if($('save-review'))$('save-review').onclick=async()=>{
  const v=unit().research.review;
  v.source=$('review-source').value.trim();
  v.sourceDate=$('review-date').value;
  v.observation=$('review-observation').value.trim();
  v.conclusion=$('review-conclusion').value.trim();
  v.status=v.source&&v.sourceDate&&v.observation&&v.conclusion?'已记录外部证据':'待独立核查';
  v.recordedAt=new Date().toISOString();
  try{
   await window.persistCurrentReview();
   notice('核查记录已保存在此浏览器；可导出 JSON 永久留存。');
  }catch{
   notice('浏览器保存失败，请立即导出 JSON。');
  }
  render();
 };
 if($('reset-review'))$('reset-review').onclick=async()=>{
  await window.resetDemoUnitReview(unit().id);
  notice('已恢复该案例的初始核查状态。');
  render();
 };
 if($('research-csv'))$('research-csv').onclick=()=>window.downloadResearchCsv();
 if($('open-evidence'))$('open-evidence').onclick=showEvidence;
}

async function showEvidence(){
 const ticket=++evidenceTicket,u=unit(),pair=view==='dates'?report.dateAnalysis.pairs[pairIndex]:null,selectedWidth=width;
 dialog(`${u.name} · ${width} m 影像证据`,'<p id="evidence-progress" role="status">正在读取真实影像…</p>');$('info-dialog').classList.add('evidence-dialog');
 try{
  const e=await window.researchEvidence(report,u,selectedWidth,pair,(_,message)=>{if(ticket===evidenceTicket&&$('evidence-progress'))$('evidence-progress').textContent=message;});
  if(ticket!==evidenceTicket||!$('info-dialog').open)return;
  const expected=(pair?pair.units[u.id].buffers:u.buffers).find(r=>r.width===selectedWidth).common;
  if(e.commonCount!==expected)throw Error(`证据像元与统计不一致（${e.commonCount}/${expected}），已停止显示。`);
  const SCALE=12;
  $('dialog-body').innerHTML=`<p>两图使用同一 10 m UTM 网格与统一反射率拉伸。当前 ${selectedWidth} m 共同有效像元：<strong>${e.commonCount}</strong> 个。移动鼠标可同步探查任意 10 m 像元的双期数值与距离带归属。</p><div class="evidence-controls"><div><label for="evidence-layer">显示图层</label><select id="evidence-layer"><option value="rgb">真彩色（B4/B3/B2）</option><option value="ndvi">单期 NDVI 植被指数</option><option value="diff">共同像元 ΔNDVI（后期 − 前期）</option><option value="scl">云、云影与场景分类（SCL）</option><option value="common">共同有效像元（青色高亮）</option><option value="count">所选月份有效观测次数</option></select></div><label class="ring-toggle"><input type="checkbox" id="evidence-rings" checked>叠加 50 / 100 / 150 m 分带边界</label></div><div class="evidence-pair">${e.images.map((s,i)=>`<figure><h3>${i===0?'前期':'后期'} · ${esc(s.date)}</h3><canvas id="evidence-${i}" width="${e.nx*SCALE}" height="${e.ny*SCALE}" aria-label="${esc(s.date)}影像证据"></canvas></figure>`).join('')}</div><output id="evidence-probe" class="evidence-probe" aria-live="polite">将鼠标移至影像像元上，查看该 10 m 位置的距离带、NDVI、ΔNDVI、SCL 分类与有效观测次数。</output><p id="evidence-key" class="evidence-key"></p><details><summary>影像来源与显示口径</summary><p>Sentinel-2 L2A Collection 1；真彩色统一反射率 0–0.3、gamma 2.2；半透明灰遮罩表示当前 ${selectedWidth} m 候选陆地范围之外。场景分类来自 SCL，未另加云概率模型。</p>${e.images.map(s=>`<p>${esc(s.date)}：${s.ids.map(esc).join('、')}</p>`).join('')}<p>此面板用于原观测空间定位与质量复核，尚不能替代独立地面资料确认变化原因。</p></details>`;
  const imgs=await Promise.all(e.images.map(async s=>{const im=new Image();im.src=s.rgb;await im.decode();return im;}));
  const rawRgb=imgs.map(im=>{const c=document.createElement('canvas');c.width=e.nx;c.height=e.ny;const cx=c.getContext('2d');cx.drawImage(im,0,0);return cx.getImageData(0,0,e.nx,e.ny).data;});
  const maxCount=Math.max(1,...e.images.flatMap(s=>s.count));
  const maxRing=selectedWidth/50-1;
  let hoverIdx=-1;

  function draw(){
   const layerMode=$('evidence-layer').value,showRings=$('evidence-rings').checked;
   for(let k=0;k<2;k++){
    const canvas=$('evidence-'+k),ctx=canvas.getContext('2d');
    const small=document.createElement('canvas');small.width=e.nx;small.height=e.ny;
    const sctx=small.getContext('2d'),px=sctx.createImageData(e.nx,e.ny);
    const src=rawRgb[k];
    for(let i=0;i<e.nx*e.ny;i++){
     let color=[src[i*4],src[i*4+1],src[i*4+2]];
     if(!e.candidate[i]){
      const lum=Math.round(color[0]*.3+color[1]*.59+color[2]*.11);
      color=[Math.round(lum*.35+145),Math.round(lum*.35+150),Math.round(lum*.35+148)];
     }else if(layerMode==='common'){
      if(e.common[i])color=[0,225,225];
     }else if(layerMode==='scl'){
      const s=e.images[k].scl[i];
      color=({3:[90,45,130],4:[50,140,65],5:[195,175,130],6:[40,100,195],8:[255,180,60],9:[250,250,250],10:[245,110,200]})[s]||[140,140,140];
     }else if(layerMode==='count'){
      const v=e.images[k].count[i],t=v/maxCount;
      color=[Math.round(235-200*t),Math.round(240-100*t),Math.round(245-155*t)];
     }else if(layerMode==='ndvi'){
      color=ndviColor(e.images[k].ndvi[i])||[148,152,150];
     }else if(layerMode==='diff'){
      if(e.common[i]){
       color=diffColor(e.images[1].ndvi[i]-e.images[0].ndvi[i])||[170,174,172];
      }else{
       const lum=Math.round(color[0]*.3+color[1]*.59+color[2]*.11);
       color=[Math.round(lum*.45+120),Math.round(lum*.45+124),Math.round(lum*.45+122)];
      }
     }
     px.data[i*4]=color[0];px.data[i*4+1]=color[1];px.data[i*4+2]=color[2];px.data[i*4+3]=255;
    }
    sctx.putImageData(px,0,0);
    ctx.imageSmoothingEnabled=false;
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(small,0,0,canvas.width,canvas.height);

    if(showRings&&e.ring){
     ctx.lineWidth=1.5;
     for(let rLevel=0;rLevel<=maxRing;rLevel++){
      ctx.strokeStyle=RING_COLORS[rLevel];
      ctx.beginPath();
      for(let y=0;y<e.ny;y++)for(let x=0;x<e.nx;x++){
       const idx=y*e.nx+x;
       const insideRing=e.ring[idx]>=0&&e.ring[idx]<=rLevel;
       if(!insideRing)continue;
       const check=(nx2,ny2)=>nx2<0||ny2<0||nx2>=e.nx||ny2>=e.ny||!(e.ring[ny2*e.nx+nx2]>=0&&e.ring[ny2*e.nx+nx2]<=rLevel);
       const px0=x*SCALE,py0=y*SCALE;
       if(check(x,y-1)){ctx.moveTo(px0,py0);ctx.lineTo(px0+SCALE,py0);}
       if(check(x,y+1)){ctx.moveTo(px0,py0+SCALE);ctx.lineTo(px0+SCALE,py0+SCALE);}
       if(check(x-1,y)){ctx.moveTo(px0,py0);ctx.lineTo(px0,py0+SCALE);}
       if(check(x+1,y)){ctx.moveTo(px0+SCALE,py0);ctx.lineTo(px0+SCALE,py0+SCALE);}
      }
      ctx.stroke();
     }
    }
    if(hoverIdx>=0){
     const hx=(hoverIdx%e.nx)*SCALE,hy=Math.floor(hoverIdx/e.nx)*SCALE;
     ctx.strokeStyle='#ffffff';ctx.lineWidth=2.5;ctx.strokeRect(hx+.5,hy+.5,SCALE-1,SCALE-1);
     ctx.strokeStyle='#111111';ctx.lineWidth=1;ctx.strokeRect(hx-.5,hy-.5,SCALE+1,SCALE+1);
    }
   }
   const legends={
    rgb:'真彩色用于核对地表地物、水陆边界与薄云阴影；外围浅灰区位于当前候选范围外。',
    ndvi:'单期 NDVI：棕褐（≤0 水体/裸地）→ 浅黄绿（0.2 稀疏草地/混合像元）→ 深绿（≥0.7 茂密植被）；灰：当期云影或非 SCL 4/5 缺测。',
    diff:'共同像元 ΔNDVI（后期 − 前期）：红褐（下降 ≤−0.12）← 米白（0）→ 深绿（上升 ≥+0.12）；非共同像元以浅灰底显示。',
    scl:'SCL 分类：紫=云影(3)；绿=植被(4)；棕=非植被(5)；蓝=水体(6)；橙/白=云(8/9)；粉=薄卷云(10)；灰=其他/无数据。',
    common:'青色：原选、当前日期与两年中位数均有效的共同像元（严格参与均值统计）；其余候选像元保留真彩色。',
    count:`深色表示所选月份有效观测次数较多；两图统一色阶 0–${Math.max(...e.images.flatMap(s=>s.count))} 次（参与中位数需 ≥3 次）。`
   };
   $('evidence-key').textContent=legends[layerMode]+(showRings?' 环带轮廓：金线 0–50 m，青线 50–100 m，蓝线 100–150 m。':'');
  }

  function inspectAt(canvas,ev){
   const rect=canvas.getBoundingClientRect();
   if(!rect.width||!rect.height)return;
   const x=Math.floor((ev.clientX-rect.left)/rect.width*e.nx),y=Math.floor((ev.clientY-rect.top)/rect.height*e.ny);
   if(x<0||y<0||x>=e.nx||y>=e.ny)return;
   const idx=y*e.nx+x;
   if(idx===hoverIdx)return;
   hoverIdx=idx;draw();
   const bandIdx=e.ring?e.ring[idx]:-1;
   const bandText=bandIdx===0?'0–50 m':bandIdx===1?'50–100 m':bandIdx===2?'100–150 m':'150 m 外 / 非陆地候选';
   const v0=e.images[0].ndvi[idx],v1=e.images[1].ndvi[idx];
   const dv=Number.isFinite(v0)&&Number.isFinite(v1)?fmt(v1-v0):'—';
   const nFmt=v=>Number.isFinite(v)?v.toFixed(3):'缺测';
   const s0=SCL_LABELS[e.images[0].scl[idx]]||`SCL(${e.images[0].scl[idx]})`,s1=SCL_LABELS[e.images[1].scl[idx]]||`SCL(${e.images[1].scl[idx]})`;
   $('evidence-probe').textContent=`像元 (${x+1}, ${y+1}) · 距离带：${bandText} · ${e.common[idx]?'共同有效像元':e.candidate[idx]?'候选但未入共同交集':'当前宽度外'} ｜ ${e.images[0].date}: NDVI ${nFmt(v0)}, ${s0}, 所选月份有效 ${e.images[0].count[idx]} 次 ｜ ${e.images[1].date}: NDVI ${nFmt(v1)}, ${s1}, 所选月份有效 ${e.images[1].count[idx]} 次 ｜ ΔNDVI: ${dv}`;
  }

  [0,1].forEach(k=>{
   const c=$('evidence-'+k);
   c.onmousemove=ev=>inspectAt(c,ev);
   c.onclick=ev=>inspectAt(c,ev);
   c.onmouseleave=()=>{hoverIdx=-1;draw();};
  });
  $('evidence-layer').onchange=draw;
  $('evidence-rings').onchange=draw;
  draw();
 }catch(err){
  if(ticket===evidenceTicket&&$('info-dialog').open)$('dialog-body').innerHTML='<p role="alert">'+esc(err.message)+'</p><p>现有统计仍可查看；影像证据未加载完成，不据此新增判断。</p>';
 }
}
