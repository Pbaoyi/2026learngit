'use strict';
const $=id=>document.getElementById(id), esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=v=>v==null?'—':(v>0?'+':'')+v.toFixed(3), colors={positive:'#21775a',negative:'#b24e39',near:'#b29a56',low:'#9ba69e'};
let report, demo, demoInitialReviews={}, unitId='S04', view='comparison', mode='single', width=100, pairIndex=0, draft=null, drawing=null, vertices=[], busy=false, activeFilter='all', memoryScenePack=null;
const map=L.map('map').setView([31.317,120.69],14), layers=L.layerGroup().addTo(map), highlights=L.layerGroup().addTo(map), sketch=L.layerGroup().addTo(map);
L.control.scale({imperial:false}).addTo(map);
const streets=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OpenStreetMap contributors'});
streets.on('tileerror',()=>notice('街道底图暂不可用；可继续上传边界，金鸡湖影像不受影响。'));
let satellite;
const unit=()=>report?.units.find(u=>u.id===unitId)||report?.units[0];
const tone=(v,usable=true)=>!usable||v==null?'low':v>report.threshold?'positive':v< -report.threshold?'negative':'near';
const label=(v,usable)=>({positive:'上升',negative:'下降',near:'接近零',low:'覆盖不足'})[tone(v,usable)];
function notice(text){$('status').textContent=text;}
function error(text){$('form-error').textContent=text;$('form-error').hidden=!text;}
function geo(g,style){return L.geoJSON(g,{style});}
function fit(){map.invalidateSize();const g=draft||report?.geometry;if(g)map.fitBounds(geo(g).getBounds(),{padding:[24,24],maxZoom:17});}

function syncBasemapForReport(r){
 if(!demo?.basemap)return;
 const insideDemo=L.latLngBounds(demo.basemap.bounds).contains(geo(r.geometry).getBounds());
 if(!insideDemo&&!map.hasLayer(streets)){streets.addTo(map);streets.bringToBack();$('toggle-basemap').setAttribute('aria-pressed','true');}
}

function isReference(p,r=report){return p.dates.join('/')===r.originalDates.join('/');}
function alternatives(r,id){
 return r.dateAnalysis.pairs.filter(p=>!isReference(p,r)&&(id?p.units[id]?.eligible:Object.values(p.units).some(row=>row.eligible)));
}
function dateCounts(r,id){
 const n=alternatives(r).length,rows=alternatives(r,id);
 return '日历匹配 '+r.dateAnalysis.candidatePairs+' 组，有共同像元 '+r.dateAnalysis.availablePairs+' 组（含原选）。全区有 '+n+' 组替换日期至少一处达标，当前单元有 '+rows.length+' 组至少一个宽度达标，其中 '+rows.filter(p=>p.units[id].dateSensitive).length+' 组改变分类，'+rows.filter(p=>p.units[id].flip).length+' 组跨宽度翻转。';
}
function firstAlternative(r,id){
 const rows=alternatives(r,id), preset=r.dateAnalysis.presets?.[id];
 const pick=rows.find(p=>p.dates.join('/')===preset?.join('/'))||rows[0]||alternatives(r)[0]||r.dateAnalysis.pairs.find(p=>!isReference(p,r));
 return Math.max(0,r.dateAnalysis.pairs.indexOf(pick));
}
function setReport(r,{resetControls=false}={}){
 report=r;
 if(resetControls){view='comparison';mode='single';width=100;}
 activeFilter='all';
 unitId=r.units.some(u=>u.id===unitId)?unitId:r.units[0].id;
 pairIndex=firstAlternative(r,unitId);draft=null;closeBuilder();
 $('report-title').textContent=r.title;
 $('report-type').textContent=r.type==='demo'?'默认演示案例 · 已核验数据':'自选区域 · 实际影像计算';
 $('report-subtitle').textContent=`${r.years.join(' → ')} · ${r.months.join('–')} 月 · ${r.units.length} 个分析单元`;
 $('unit').innerHTML=r.units.map(u=>`<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('');
 $('date-pair').innerHTML=r.dateAnalysis.pairs.map((p,i)=>`<option value="${i}">${p.dates.join(' / ')}${isReference(p,r)?'（原选）':!Object.values(p.units).some(t=>t.eligible)?'（全区未达标）':''}</option>`).join('');
 $('source-label').textContent=`Sentinel-2 L2A · 10 m · ${r.kind==='line'?'沿线分段':'区域网格邻域'}`;
 syncBasemapForReport(r);
 render();
 setTimeout(()=>{map.invalidateSize();fit();},160);
}

function unitMatchesFilter(u,f){
 if(f==='all')return true;
 if(f==='stable')return !u.lowWidths.length&&!u.widthFlip&&u.category!=='设置敏感';
 if(f==='sensitive')return u.category==='设置敏感';
 if(f==='dateFlip')return alternatives(report,u.id).some(p=>p.units[u.id].flip)||u.widthFlip;
 if(f==='change')return u.dateSummary?.changedPairs>0;
 if(f==='decrease')return u.buffers.some(v=>v.usable&&[v.single[0],v.median[0]].some(x=>x!=null&&x < -report.threshold));
 if(f==='low')return u.lowWidths.length>0;
 return true;
}

function renderUnitOverview(){
 const el=$('unit-overview');if(!el||!report)return;
 const defs=[
  ['all','全部',()=>true],
  ['stable','原六组一致',u=>unitMatchesFilter(u,'stable')],
  ['sensitive','原六组分歧',u=>unitMatchesFilter(u,'sensitive')],
  ['decrease','六组有下降',u=>unitMatchesFilter(u,'decrease')],
  ['change','换日变类',u=>unitMatchesFilter(u,'change')],
  ['dateFlip','翻转线索',u=>unitMatchesFilter(u,'dateFlip')],
  ['low','覆盖不足',u=>unitMatchesFilter(u,'low')]
 ];
 el.innerHTML=defs.map(([k,title,fn])=>{
  const list=report.units.filter(fn);
  if(k!=='all'&&!list.length)return `<button type="button" disabled class="chip" data-filter="${k}" title="当前没有符合条件的单元">${title} <b>0</b></button>`;
  return `<button type="button" class="chip" data-filter="${k}" aria-pressed="${activeFilter===k}">${title} <b>${list.length}</b></button>`;
 }).join('');
 el.querySelectorAll('[data-filter]').forEach(btn=>{
  btn.onclick=()=>{
   const f=btn.dataset.filter;
   const matches=report.units.filter(u=>unitMatchesFilter(u,f));
   if(!matches.length)return;
   if(activeFilter===f&&f!=='all'){
    const idx=matches.findIndex(u=>u.id===unitId);
    unitId=matches[(idx+1)%matches.length].id;
   }else{
    activeFilter=f;
    if(!matches.some(u=>u.id===unitId))unitId=matches[0].id;
   }
   render();
  };
 });
}

function renderMap(){
 layers.clearLayers();highlights.clearLayers();
 for(const u of report.units){
  const row=u.buffers.find(r=>r.width===width);
  const dr=report.dateAnalysis.pairs[pairIndex]?.units[u.id]?.buffers.find(r=>r.width===width);
  const col=view==='dates'?colors[tone(dr?.alternative,dr?.usable)]:view==='stability'?(u.lowWidths.length?'#9ba69e':u.widthFlip?'#b24e39':u.category==='设置敏感'?'#38668f':'#21775a'):colors[tone(row[mode][0],row.usable)];
  const dimmed=activeFilter!=='all'&&!unitMatchesFilter(u,activeFilter);
  const layer=geo(u.geometry,{color:col,weight:u.id===unitId?8:5,opacity:dimmed?.35:1,fillColor:col,fillOpacity:dimmed?.12:.35}).addTo(layers);
  layer.bindTooltip(esc(u.name));
  layer.on('click',()=>{if(!drawing&&!draft){unitId=u.id;render();}});
 }
 const u=unit(),row=u.buffers.find(r=>r.width===width);
 const showBands=typeof researchTab!=='undefined'&&researchTab==='bands';
 if(showBands){
  const ringStyles={50:{color:'#d9a420',dash:null},100:{color:'#1d8a8a',dash:'6 4'},150:{color:'#38668f',dash:'2 5'}};
  [...u.buffers].reverse().forEach(bRow=>{
   const st=ringStyles[bRow.width]||{color:'#e9c85d',dash:null};
   const isCurrent=bRow.width===width;
   if(bRow.geometry)geo(bRow.geometry,{color:st.color,weight:isCurrent?3:1.8,dashArray:st.dash,fillOpacity:isCurrent?.12:.03}).addTo(highlights);
   else if(u.center)L.circle([u.center[1],u.center[0]],{radius:bRow.width,color:st.color,weight:isCurrent?2.8:1.6,dashArray:st.dash,fillOpacity:isCurrent?.1:.02}).addTo(highlights);
  });
 }else{
  if(row.geometry)geo(row.geometry,{color:'#e9c85d',weight:2,fillOpacity:.15}).addTo(highlights);
  else if(u.center)L.circle([u.center[1],u.center[0]],{radius:width,color:'#173c36',weight:2,fillOpacity:.08}).addTo(highlights);
 }
 if(view==='stability'){
  $('legend').innerHTML=[['#21775a','原六组一致'],['#38668f','设置敏感'],['#9ba69e','覆盖不足'],['#b24e39','跨阈值翻转']].map(([c,t])=>`<span class="legend-item"><i class="swatch" style="background:${c}"></i>${t}</span>`).join('');
 }else{
  $('legend').innerHTML=Object.entries(colors).map(([k,c])=>`<span class="legend-item"><i class="swatch" style="background:${c}"></i>${({positive:'上升',negative:'下降',near:'接近零',low:'覆盖不足'})[k]}</span>`).join('');
 }
 if(showBands)$('legend').innerHTML+=`<span class="legend-item"><i class="swatch ring-swatch"></i>地图叠加 50 / 100 / 150 m 分带</span>`;
}

function table(rows){return `<div class="table-wrap"><table><thead><tr><th>范围</th><th>单景 Δ</th><th>中位数 Δ</th><th>覆盖</th></tr></thead><tbody>${rows.map(r=>`<tr class="${r.width===width?'active':''}"><th>${r.width} m</th>${['single','median'].map(m=>`<td class="${tone(r[m][0],r.usable)}">${fmt(r[m][0])}</td>`).join('')}<td>${r.coverage.toFixed(1)}%</td></tr>`).join('')}</tbody></table></div>`;}
function chart(rows){const vals=rows.flatMap(r=>[r.original,r.alternative,r.median]).filter(v=>v!=null),limit=Math.max(.06,...vals.map(Math.abs))*1.2,y=v=>110-v/limit*80,x=i=>50+i*130;let s=`<svg class="chart" viewBox="0 0 360 220" role="img" aria-label="三个宽度下的日期敏感性变化，精确值见下表">`;for(const v of [-report.threshold,0,report.threshold])s+=`<line x1="40" x2="330" y1="${y(v)}" y2="${y(v)}" stroke="#c6d2c9" stroke-dasharray="4 4"/><text x="3" y="${y(v)+4}">${v.toFixed(2)}</text>`;['original','alternative','median'].forEach((k,j)=>{const c=['#38668f','#b24e39','#21775a'][j];s+=`<polyline fill="none" stroke="${c}" stroke-width="2.5" points="${rows.map((r,i)=>r[k]==null?'':`${x(i)},${y(r[k])}`).join(' ')}"/>`;rows.forEach((r,i)=>{if(r[k]!=null)s+=`<circle cx="${x(i)}" cy="${y(r[k])}" r="4" fill="${c}"/>`;});});return s+rows.map((r,i)=>`<text x="${x(i)-15}" y="210">${r.width} m</text>`).join('')+'</svg>';}

function render(){
 if(!report||draft||drawing)return;
 renderUnitOverview();
 const u=unit(),r=u.buffers.find(r=>r.width===width);
 $('unit').value=u.id;$('width').value=width;$('date-pair').value=pairIndex;
 $('date-controls').hidden=view!=='dates';$('mode-switch').hidden=view==='dates';$('case-shortcuts').hidden=report.type!=='demo';
 document.querySelectorAll('[data-view]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.view===view));
 document.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.mode===mode));
 let html=`<div class="result-title"><h2>${esc(u.name)}</h2><span class="badge">${esc(view==='comparison'?label(r[mode][0],r.usable):view==='stability'?'原六组 · '+u.category:'固定共同像元')}</span></div>`;
 if(view==='dates'){
  const p=report.dateAnalysis.pairs[pairIndex],d=p.units[u.id];
  html+=`<p class="result-note">原选 ${report.originalDates.join(' / ')}<br>${isReference(p)?'当前为原选基准':'替换 '+p.dates.join(' / ')}</p><div class="chart-legend"><span><i style="background:#38668f"></i>原选单景</span><span><i style="background:#b24e39"></i>替换单景</span><span><i style="background:#21775a"></i>多景中位数</span></div>${chart(d.buffers)}<div class="table-wrap"><table><thead><tr><th>设置</th>${d.buffers.map(r=>`<th>${r.width} m</th>`).join('')}</tr></thead><tbody>${[['original','原选'],['alternative','替换'],['median','中位数']].map(([k,n])=>`<tr><th>${n}</th>${d.buffers.map(r=>`<td class="${tone(r[k],r.usable)}">${fmt(r[k])}</td>`).join('')}</tr>`).join('')}<tr><th>共同像元</th>${d.buffers.map(r=>`<td>${r.common}/${r.total}</td>`).join('')}</tr></tbody></table></div><p class="explain">${isReference(p)?'原选基准与自身相同。请选择其他日期对进行比较。':!d.eligible?'':d.flip?'替换日期后存在合格的跨宽度翻转。':d.dateSensitive?'替换日期后，至少一个合格宽度的变化类别不同。':'本组日期未发现合格的类别改变。'} ${d.eligible?'':'本组共同覆盖不足，不能据此判断稳定。'}</p><p class="rule-note">${dateCounts(report,u.id)} 每一组都固定共同位置复算，组间可用位置可能不同。</p>`;
 }else{
  html+=`<p class="result-note">${report.kind==='line'?'沿线累计缓冲区':'网格代表点累计邻域，裁剪至研究边界'} · ${report.originalDates.join(' / ')}</p>`;
  if(view==='comparison')html+=`<div class="metrics"><div><small>ΔNDVI</small><strong class="${tone(r[mode][0],r.usable)}">${fmt(r[mode][0])}</strong><span>${report.years.join(' → ')}</span></div><div><small>共同覆盖率</small><strong>${r.coverage.toFixed(1)}%</strong><span>${r.common} / ${r.total} 个像元</span></div></div>`;
  html+=table(u.buffers);
  html+=`<p class="explain">${u.lowWidths.length?'覆盖不足的宽度：'+u.lowWidths.join('、')+' m。数值仅供参考。':'三个宽度均通过共同像元门槛。'} ${u.widthFlip?'存在超过相反阈值的跨宽度翻转。':''}</p>`;
  if(view==='stability')html+=`<p class="explain">${dateCounts(report,u.id)}</p>`;
  html+=`<p class="rule-note">判别阈值 ±${report.threshold}。共同像元 ≥30，覆盖率 ≥60%。累计范围相互重叠；阈值分类不等于统计显著性。</p>`;
 }
 $('results').innerHTML=html+researchPanel(u);bindResearch();renderMap();
}

function openBuilder(){if(busy)return;$('builder').hidden=false;$('workbench').classList.add('editing');$('result-controls').hidden=true;$('results').innerHTML='<h2 class="draft-heading">分析你的区域</h2><p class="empty">在地图上圈选区域或上传边界，再选择两个年份。</p><ul class="draft-list"><li>三种累计范围 × 三层互不重叠空间分带</li><li>原选单景与多景中位数对照 + 日期敏感性</li><li>真实可见光、NDVI 差值与云影影像证据</li></ul>';layers.clearLayers();highlights.clearLayers();setTimeout(()=>map.invalidateSize(),80);}
function closeBuilder(){drawing=null;vertices=[];sketch.clearLayers();$('builder').hidden=true;$('workbench').classList.remove('editing','drawing');$('drawing-actions').hidden=true;$('result-controls').hidden=false;setTimeout(()=>map.invalidateSize(),80);}
function setDraft(g,name){if(busy)return;let geoms=g.type==='FeatureCollection'?g.features.map(f=>f.geometry):[g.type==='Feature'?g.geometry:g];if(!geoms.length||geoms.some(g=>!['Polygon','MultiPolygon','LineString'].includes(g?.type)))throw Error('支持多边形或一条连续线路。');let coords=JSON.stringify(geoms);if(coords.length>1500000)throw Error('边界节点过多。');const layer=geo(g);const b=layer.getBounds();if(!b.isValid()||Math.abs(b.getWest())>180||Math.abs(b.getEast())>180||b.getSouth() < -56||b.getNorth()>82||b.getEast()-b.getWest()>1||b.getNorth()-b.getSouth()>1)throw Error('请使用 WGS84 经纬度的小范围边界。');if(satellite&&!L.latLngBounds(demo.basemap.bounds).contains(b)){streets.addTo(map);streets.bringToBack();$('toggle-basemap').setAttribute('aria-pressed','true');}draft=g;drawing=null;$('drawing-actions').hidden=true;$('workbench').classList.remove('drawing');sketch.clearLayers();layer.setStyle({color:'#195c49',weight:3,fillOpacity:.15}).addTo(sketch);$('line-options').hidden=geoms[0].type!=='LineString';$('boundary-status').textContent=name||'已选定边界';error('');map.fitBounds(b,{padding:[24,24],maxZoom:17});}
function redraw(){sketch.clearLayers();if(vertices.length)L.polyline(vertices,{color:'#195c49',weight:3}).addTo(sketch);vertices.forEach(p=>L.circleMarker(p,{radius:4,color:'#195c49'}).addTo(sketch));$('drawing-hint').textContent=`已添加 ${vertices.length} 个点。${drawing==='polygon'?'至少3点':'至少2点'}后点击完成绘制。`;}
map.on('click',e=>{if(drawing){vertices.push(e.latlng);redraw();}});
for(const kind of ['polygon','line'])$('draw-'+kind).onclick=()=>{draft=null;drawing=kind;vertices=[];sketch.clearLayers();$('drawing-actions').hidden=false;$('workbench').classList.add('drawing');redraw();};
$('undo-draw').onclick=()=>{vertices.pop();redraw();};$('cancel-draw').onclick=()=>{drawing=null;sketch.clearLayers();$('drawing-actions').hidden=true;$('workbench').classList.remove('drawing');};
$('finish-draw').onclick=()=>{if(vertices.length<(drawing==='polygon'?3:2))return error('绘制点数不足。');const c=vertices.map(p=>[p.lng,p.lat]);const g=drawing==='polygon'?{type:'Polygon',coordinates:[[...c,c[0]]]}:{type:'LineString',coordinates:c};setDraft(g,'地图绘制边界');};
function parseKml(text){const doc=new DOMParser().parseFromString(text,'application/xml');if(doc.querySelector('parsererror'))throw Error('KML 文件无法解析。');const coords=n=>(n?.textContent||'').trim().split(/\s+/).filter(Boolean).map(s=>s.split(',').slice(0,2).map(Number));const geometries=[...doc.getElementsByTagName('Polygon')].map(p=>({type:'Polygon',coordinates:[...p.getElementsByTagName('LinearRing')].map(r=>coords(r.getElementsByTagName('coordinates')[0]))}));for(const l of doc.getElementsByTagName('LineString'))geometries.push({type:'LineString',coordinates:coords(l.getElementsByTagName('coordinates')[0])});if(!geometries.length)throw Error('KML 中未找到多边形或线路。');return {type:'FeatureCollection',features:geometries.map(geometry=>({type:'Feature',properties:{},geometry}))};}

function isSavedReportObject(obj){
 return Boolean(obj&&typeof obj==='object'&&Array.isArray(obj.units)&&obj.units.length>0&&Array.isArray(obj.years)&&obj.years.length===2&&obj.dateAnalysis?.pairs&&obj.geometry);
}

async function importReportObject(r,sourceName='结果文件'){
 if(!isSavedReportObject(r))throw Error('文件不是有效的绿地变化分析结果 JSON。');
 if(r.type!=='demo'){
  try{await savedReport('save',r);$('history').hidden=false;}catch{}
 }
 if($('info-dialog').open)$('info-dialog').close();
 unitId=r.units[0].id;
 setReport(r,{resetControls:true});
 notice(`已导入分析结果：${r.title||sourceName}`);
}

$('boundary-file').onchange=async e=>{try{const f=e.target.files[0];if(!f)return;if(f.size>12000000)throw Error('文件过大。');const s=await f.text();if(f.name.toLowerCase().endsWith('.kml')){if(f.size>2000000)throw Error('边界文件超过 2 MB。');setDraft(parseKml(s),f.name);}else{const parsed=JSON.parse(s);if(isSavedReportObject(parsed)){await importReportObject(parsed,f.name);return;}if(f.size>2000000)throw Error('边界文件超过 2 MB。');setDraft(parsed,f.name);}}catch(e){error(e.message);}finally{e.target.value='';}};
$('report-file').onchange=async e=>{try{const f=e.target.files[0];if(!f)return;if(f.size>15000000)throw Error('结果文件超过 15 MB。');await importReportObject(JSON.parse(await f.text()),f.name);}catch(err){notice(err.message);error(err.message);}finally{e.target.value='';}};
if($('import-builder'))$('import-builder').onclick=()=>$('report-file').click();
$('sample').onclick=async()=>{try{setDraft(await (await fetch('data/sample-boundary.geojson')).json(),'城市广场周边 · 真实影像试算');$('task-name').value='城市广场周边';}catch(e){error(e.message);}};
$('new-analysis').onclick=openBuilder;$('close-builder').onclick=()=>{draft=null;closeBuilder();render();};

let activeWorker=null;
function dbStore(action,key,value){return new Promise((resolve,reject)=>{
 const open=indexedDB.open('green-change-public',1);open.onupgradeneeded=()=>open.result.createObjectStore('reports');open.onerror=()=>reject(open.error);
 open.onsuccess=()=>{const db=open.result,write=action==='put'||action==='delete',tx=db.transaction('reports',write?'readwrite':'readonly'),store=tx.objectStore('reports');const req=action==='put'?store.put(value,key):action==='delete'?store.delete(key):store.get(key);let out;req.onsuccess=()=>out=req.result;tx.oncomplete=()=>{db.close();resolve(out);};tx.onerror=()=>{db.close();reject(tx.error);};};
});}
function savedReport(action,rep){return dbStore(action==='save'?'put':'get','latest',rep);}

window.getCachedScenePack=async function(rep){
 const g=rep?.research?.grid;if(!g)return null;
 const matches=p=>Boolean(p?.buffer&&p.epsg===g.epsg&&JSON.stringify(p.bounds)===JSON.stringify(g.bounds)&&JSON.stringify(p.years)===JSON.stringify(rep.years)&&JSON.stringify(p.months)===JSON.stringify(rep.months));
 if(matches(memoryScenePack))return memoryScenePack;
 try{const stored=await dbStore('get','latest-scenes');if(matches(stored)){memoryScenePack=stored;return stored;}}catch{}
 return null;
};

async function persistReviewForCurrentReport(){
 if(report.type==='demo'){
  const reviews={};
  for(const u of report.units){
   const r=u.research?.review;
   if(r&&(r.source||r.sourceDate||r.observation||r.conclusion||r.recordedAt))reviews[u.id]={status:r.status,source:r.source,sourceDate:r.sourceDate,observation:r.observation,conclusion:r.conclusion,recordedAt:r.recordedAt};
  }
  await dbStore('put','demo-reviews',reviews);
 }else{
  await savedReport('save',report);
  $('history').hidden=false;
 }
}
window.persistCurrentReview=persistReviewForCurrentReport;
window.resetDemoUnitReview=async function(id){
 if(report?.type!=='demo'||!demoInitialReviews[id])return;
 const u=report.units.find(x=>x.id===id);if(!u?.research)return;
 u.research.review=JSON.parse(JSON.stringify(demoInitialReviews[id]));
 await persistReviewForCurrentReport();
};

function applyDemoReviews(demoRep,savedMap){
 if(!demoRep||!savedMap||typeof savedMap!=='object')return;
 for(const u of demoRep.units){
  if(savedMap[u.id]&&u.research?.review)Object.assign(u.research.review,savedMap[u.id]);
 }
}

function calculatePublic(payload){return new Promise((resolve,reject)=>{
 const worker=new Worker('analysis-worker.js',{type:'module'});activeWorker=worker;
 const fail=e=>{worker.terminate();activeWorker=null;reject(Error(e));};
 const cancel=document.getElementById('cancel-analysis');cancel.hidden=false;cancel.onclick=()=>fail('已取消分析，可修改范围后重新开始。');
 worker.onerror=event=>fail(event.message||'浏览器计算组件未启动，请刷新后重试。');
 worker.onmessage=({data})=>{
  if(data.type==='progress'){$('results').innerHTML=`<h2 class="draft-heading">正在分析</h2><p class="empty">${esc(data.message)}</p><div class="progress"><span style="width:${data.percent}%"></span></div><p class="hint">计算在此浏览器进行，请保持页面打开。新区域需要联网读取影像。</p>`;notice(data.message);}
  if(data.type==='error')fail(data.message);
  if(data.type==='done'){worker.terminate();activeWorker=null;resolve({report:data.report,scenePack:data.scenePack||null});}
 };worker.postMessage({payload});
});}

$('analysis-form').onsubmit=async e=>{
 e.preventDefault();if(busy)return;if(!draft)return error('请先完成绘制或上传边界。');
 error('');const payload={geometry:draft,title:$('task-name').value,yearBefore:+$('year-before').value,yearAfter:+$('year-after').value,monthStart:+$('month-start').value,monthEnd:+$('month-end').value,threshold:+$('threshold').value,maxGap:+$('date-gap').value,side:$('line-side').value};
 busy=true;const controls=[...$('analysis-form').querySelectorAll('input,select,button'),$('close-builder'),$('new-analysis')];controls.forEach(el=>el.disabled=true);
 try{
  const {report:r,scenePack}=await calculatePublic(payload);
  if(scenePack)memoryScenePack=scenePack;
  let stored=true;
  try{
   await savedReport('save',r);
   if(scenePack&&scenePack.buffer.byteLength<=25000000)await dbStore('put','latest-scenes',scenePack);
  }catch{stored=false;}
  $('history').hidden=!stored;
  unitId=r.units[0].id;
  setReport(r,{resetControls:true});
  notice(stored?'分析完成；结果仅保存在此浏览器，可导出文件。':'分析完成；浏览器未能保存历史，请立即导出结果。');
 }
 catch(e){error(e.message);notice(e.message);$('results').innerHTML='<h2>分析未完成</h2><p class="empty">'+esc(e.message)+'</p>';}
 finally{busy=false;controls.forEach(el=>el.disabled=false);$('cancel-analysis').hidden=true;}
};

$('views').onclick=e=>{const b=e.target.closest('[data-view]');if(b){if(b.dataset.view==='dates'&&view!=='dates')pairIndex=firstAlternative(report,unitId);view=b.dataset.view;render();}};$('mode-switch').onclick=e=>{const b=e.target.closest('[data-mode]');if(b){mode=b.dataset.mode;render();}};$('unit').onchange=e=>{unitId=e.target.value;if(view==='dates'&&!report.dateAnalysis.pairs[pairIndex]?.units[unitId]?.eligible)pairIndex=firstAlternative(report,unitId);render();};$('width').onchange=e=>{width=+e.target.value;render();};$('date-pair').onchange=e=>{pairIndex=+e.target.value;render();};
function caseView(id){unitId=id;view='dates';const dates=report.dateAnalysis.presets?.[id];pairIndex=Math.max(0,report.dateAnalysis.pairs.findIndex(p=>JSON.stringify(p.dates)===JSON.stringify(dates)));render();}
$('case-shortcuts').onclick=e=>{if(e.target.dataset.case)caseView(e.target.dataset.case);};
$('fit-map').onclick=fit;$('toggle-basemap').onclick=()=>{if(map.hasLayer(streets))map.removeLayer(streets);else{streets.addTo(map);streets.bringToBack();}$('toggle-basemap').setAttribute('aria-pressed',map.hasLayer(streets));};
$('locate-form').onsubmit=e=>{e.preventDefault();const v=$('coordinates').value.split(/[,，\s]+/).filter(Boolean).map(Number);if(v.length!==2||!v.every(Number.isFinite)||Math.abs(v[0])>180||Math.abs(v[1])>85)return notice('请填写有效经度、纬度，例如 120.69,31.32');streets.addTo(map);streets.bringToBack();map.setView([v[1],v[0]],14);};
$('demo').onclick=$('home').onclick=e=>{e.preventDefault();if(busy)return notice('当前任务计算中，请稍候。');unitId='S04';setReport(demo,{resetControls:true});};
$('history').onclick=async()=>{try{if(!busy){const r=await savedReport('get');if(!r)throw Error('此浏览器尚无已保存结果。');unitId=r.units[0].id;setReport(r,{resetControls:true});}}catch(e){notice(e.message);}};
$('fullscreen').onclick=()=>document.fullscreenElement?document.exitFullscreen():document.documentElement.requestFullscreen();
function dialog(title,body){$('info-dialog').classList.remove('evidence-dialog');$('dialog-title').textContent=title;$('dialog-body').innerHTML=body;$('info-dialog').showModal();}$('close-dialog').onclick=()=>$('info-dialog').close();
$('methods').onclick=()=>dialog('分析口径与来源',`<p>变化量 = ${report.years[1]} 年 NDVI − ${report.years[0]} 年 NDVI。保留场景分类 SCL 4/5，剔除云和阴影；固定参考影像中的水体不参与陆地统计。</p><p>${report.kind==='line'?'线路按约120米分段，使用累计50/100/150米缓冲区与互不重叠的0–50/50–100/100–150米分带。新任务可选线路左侧、右侧或两侧；像元按最近线路里程唯一归属。':'区域划分为约120米网格，大范围适当增大网格。每个网格内部代表点取50/100/150米累计邻域与三层互不重叠距离带，并裁剪到研究区。'}</p><p>每年每像元至少3次有效观测，先逐像元计算时序中位数，再做区域均值。六组对照在两年单景和两年中位数均有效的像元上计算。</p><p>日期敏感性逐组取原选、替换、两年中位数的共同像元，复算三种设置与三层空间分带。共同像元至少30个且覆盖率至少60%才能判断类别。阈值 ±${report.threshold} 是可调整的描述性标准。</p><p>原六组一致指原选三种宽度、两种方法分类相同。六组有下降指任一达标组合下降。换日变类指至少一组替换日期在同一宽度改变分类。翻转线索指同一方法在两个达标宽度分别越过正负阈值。各筛选项可重叠。</p><p>单景选择规则：${esc(report.parameters.selectionRule)}。参考水体日期：${esc(report.sources.referenceDate)}。</p><p>来源：${esc(report.sources.provider)}。<a href="https://element84.com/earth-search/" target="_blank" rel="noopener">Earth Search</a> · <a href="https://github.com/bilawalsidhu/gods-eye-view" target="_blank" rel="noopener">God’s Eye View</a> 提供地图联动交互的设计参考，本项目围绕这些方法组织分析与展示。</p><p>公开版计算在访问者的浏览器内完成，上传的边界和结果不存入本站服务器。访问外部影像目录时会发送范围外包矩形和所选时段；地图服务会收到瓦片请求。历史结果与核查记录仅保存在当前浏览器，支持导出 JSON 与再次导入复核。</p><details><summary>实际观测日期与有效像元</summary><div class="source-list">${Object.entries(report.sources.observations||{}).map(([y,days])=>`<p>${y} 年</p>`+days.map(d=>`${esc(d.date)} · ${d.validPixels} 像元`).join('<br>')).join('')}</div></details>`);

function download(name,content,type){const url=URL.createObjectURL(new Blob([content],{type})),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);}

function buildResearchCsv(rep){
 const rows=[['单元','范围类型','范围_m','年份','单景变化','中位数变化','共同像元','候选像元','覆盖率','次数最小','次数中位数','次数最大','至少3次像元','平均IQR']];
 for(const u of rep.units){
  if(!u.research)continue;
  for(const b of u.research.bands)rows.push([u.id,'分带',`${b.from}-${b.to}`,'',b.single[0],b.median[0],b.common,b.total,b.coverage]);
  for(const q of u.research.quality)for(const y of q.years)rows.push([u.id,'累计观测质量',q.width,y.year,'','',y.common,y.pixels,'',y.countMin,y.countMedian,y.countMax,y.atLeastThree,y.meanIQR]);
 }
 return '\ufeff'+rows.map(row=>row.map(v=>'"'+String(v??'').replaceAll('"','""')+'"').join(',')).join('\r\n');
}
window.downloadResearchCsv=()=>download('空间分带与观测质量.csv',buildResearchCsv(report),'text/csv;charset=utf-8');

function buildUnitsGeoJson(rep){
 return {
  type:'FeatureCollection',
  name:rep.title||'绿地变化分析单元',
  features:rep.units.map(u=>{
   const props={
    id:u.id,name:u.name,category:u.category,width_flip:u.widthFlip,low_widths:u.lowWidths.join(','),
    year_before:rep.years[0],year_after:rep.years[1],orig_date_before:rep.originalDates[0],orig_date_after:rep.originalDates[1],
    eligible_pairs:u.dateSummary?.eligiblePairs??null,changed_pairs:u.dateSummary?.changedPairs??null,flip_pairs:u.dateSummary?.widthFlipPairs??null
   };
   for(const b of u.buffers){
    props[`single_${b.width}m`]=b.single[0];props[`median_${b.width}m`]=b.median[0];
    props[`common_${b.width}m`]=b.common;props[`total_${b.width}m`]=b.total;props[`cov_${b.width}m`]=Number(b.coverage.toFixed(2));props[`usable_${b.width}m`]=b.usable;
   }
   if(u.research){
    for(const rb of u.research.bands){
     const tag=`band_${rb.from}_${rb.to}`;
     props[`${tag}_single`]=rb.single[0];props[`${tag}_median`]=rb.median[0];props[`${tag}_common`]=rb.common;props[`${tag}_usable`]=rb.usable;
    }
    const rv=u.research.review;
    if(rv){props.review_status=rv.status;props.review_reason=rv.selectionReason;props.review_source=rv.source||'';props.review_conclusion=rv.conclusion||'';}
   }
   return {type:'Feature',properties:props,geometry:u.geometry};
  })
 };
}

$('export').onclick=()=>{
 const hasResearch=Boolean(report?.units?.[0]?.research);
 dialog('导出与导入结果',`<p>JSON 包含边界、全部日期对、六组对照、空间分带、观测质量及核查记录，可在任意浏览器重新导入复核。GeoJSON 可直接拖入 QGIS / ArcGIS 制图。</p><div class="exports"><button class="primary" id="json-export">下载 JSON</button><button class="secondary" id="csv-export">下载六组 CSV</button>${hasResearch?'<button class="secondary" id="modal-research-csv">下载补充统计 CSV</button>':''}<button class="secondary" id="geojson-export">下载 GIS GeoJSON</button><button class="secondary" id="import-json-modal">导入结果 JSON</button><button class="secondary" id="print-report">打印当前视图</button></div>`);
 $('json-export').onclick=()=>download('绿地变化结果.json',JSON.stringify(report,null,2),'application/json');
 $('csv-export').onclick=()=>{const rows=[['单元','宽度_m','前期年','后期年','单景变化','中位数变化','共同像元','候选像元','覆盖率','质量']];report.units.forEach(u=>u.buffers.forEach(r=>rows.push([u.id,r.width,...report.years,r.single[0],r.median[0],r.common,r.total,r.coverage,r.usable?'通过':'覆盖不足'])));download('六组对照.csv','\ufeff'+rows.map(r=>r.join(',')).join('\r\n'),'text/csv;charset=utf-8');};
 if($('modal-research-csv'))$('modal-research-csv').onclick=()=>window.downloadResearchCsv();
 $('geojson-export').onclick=()=>download('分析单元统计.geojson',JSON.stringify(buildUnitsGeoJson(report),null,2),'application/geo+json');
 $('import-json-modal').onclick=()=>$('report-file').click();
 $('print-report').onclick=()=>{$('info-dialog').close();window.print();};
};

document.addEventListener('keydown',e=>{if(/INPUT|SELECT|TEXTAREA/.test(e.target.tagName)||draft||drawing||busy||report?.type!=='demo')return;if(e.key==='1'){view='comparison';unitId='S04';render();}if(e.key==='2'){view='stability';unitId='S17';render();}if(['3','4','5'].includes(e.key))caseView({'3':'S02','4':'S03','5':'S04'}[e.key]);});
for(let y=2017;y<=new Date().getFullYear();y++)for(const id of ['year-before','year-after'])$(id).add(new Option(y,y));$('year-before').value=2024;$('year-after').value=2025;
for(let m=1;m<=12;m++)for(const id of ['month-start','month-end'])$(id).add(new Option(m+' 月',m));$('month-start').value=7;$('month-end').value=8;
savedReport('get').then(r=>{$('history').hidden=!r;}).catch(()=>{});
fetch('data/demo.json').then(r=>r.json()).then(async r=>{
 demoInitialReviews=Object.fromEntries(r.units.filter(u=>u.research?.review).map(u=>[u.id,JSON.parse(JSON.stringify(u.research.review))]));
 try{applyDemoReviews(r,await dbStore('get','demo-reviews'));}catch{}
 demo=r;satellite=L.imageOverlay(r.basemap.url,r.basemap.bounds).addTo(map);setReport(r);
}).catch(e=>{$('results').textContent='默认案例读取失败，请刷新页面重试。';notice(e.message);});
new ResizeObserver(()=>map.invalidateSize()).observe($('map'));

window.addEventListener('beforeunload',e=>{if(busy){e.preventDefault();e.returnValue='';}});
