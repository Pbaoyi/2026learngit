// Independent visual review. A mask belongs to one unit and applies equally to both years.
(()=>{
 const id=s=>document.getElementById('vm-'+s);
 const reasons=['硬化广场','道路','建筑屋顶','水陆混合','其他固定地物'];
 const value=v=>v==null?'—':(v>0?'+':'')+v.toFixed(4);
 const box=document.createElement('dialog');box.id='vm';document.body.append(box);
 let sequence=0;
 box.onclose=()=>{sequence++;box.replaceChildren()};
 function header(text){
   box.innerHTML='<div class="vm-head"><h2></h2><button class="secondary" id="vm-close">关闭</button></div><div id="vm-body"></div>';
   box.querySelector('h2').textContent=text;
   id('close').onclick=()=>box.close();
 }
 $('visual-mask').onclick=async()=>{
   const u=unit(),r=report,pair=view==='dates'?r?.dateAnalysis.pairs[pairIndex]:null;
   if(!u?.research?.masks||!r.research?.grid)return notice('此结果缺少像元位置，请先完成分析。');
   const ticket=++sequence;
   header('目视筛选 · '+(u.name?.includes(u.id)?u.name:u.id+' '+(u.name||'')));
   id('body').textContent='正在读取两期真彩色与逐像元 NDVI…';box.showModal();
   try{
     const e=await window.researchEvidence(r,u,150,pair,(_,msg)=>{if(ticket===sequence)id('body').textContent=msg},true);
     const imgs=await Promise.all(e.images.map(async s=>{const a=new Image();a.src=s.rgb;await a.decode();return a}));
     if(ticket!==sequence)return;
     review(e,r,u,pair,imgs);
   }catch(err){if(ticket===sequence)id('body').textContent='暂时无法进行筛选。'+err.message+' 原结果仍然保留。外部结果 JSON 需要配套的逐像元数据和真彩色影像。'}
 };
 function review(e,r,u,pair,imgs){
   const {nx,ny,screen:s}=e, dates=e.images.map(o=>o.date),isAlt=!!pair;
   const local=new Map(s.globalIdx.map((g,i)=>[g,i]));
   const masks=u.research.masks.map(m=>m.map(g=>local.get(g)));
   const layers=[s.original,s.seasonal];
   if(isAlt)layers.push(e.images.map(img=>img.ndvi));
   const names=['原选 Δ','时段中位数 Δ',...(isAlt?['所选单景 Δ']:[])];
   const raw=isAlt?pair.units[u.id].buffers:u.buffers;
   function stats(j,removed){
     const keep=masks[j].filter(i=>!removed.has(i)),common=keep.filter(i=>e.common[i]);
     const deltas=layers.map(([a,b])=>common.length?common.reduce((sum,i)=>sum+(b[i]-a[i]),0)/common.length:null);
     return {n:common.length,total:keep.length,ok:common.length>=30&&common.length>=keep.length*.6,deltas};
   }
   const empty=new Map(),base=masks.map((_,j)=>stats(j,empty));
   base.forEach((row,j)=>{
     const b=raw[j],expect=isAlt?[b.original,b.median,b.alternative]:[b.single[0],b.median[0]];
     if(row.n!==b.common||row.total!==b.total||row.deltas.some((v,k)=>v==null?expect[k]!=null:!Number.isFinite(expect[k])||Math.abs(v-expect[k])>1e-5))
       throw Error('逐像元复算与已保存的统计不一致，请使用相同来源和版本重新分析。');
   });
   const key='land-mask-v1:'+JSON.stringify([e.epsg,e.bounds,u.id,r.years,r.months,r.originalDates,u.research.masks]);
   let excluded=new Map(),undo=[],points=[],hover=-1,persisted=true;
   try{
     const saved=JSON.parse(localStorage.getItem(key)||'[]');
     for(const [i,t] of saved)if(Number.isInteger(i)&&e.candidate[i]&&reasons.includes(t))excluded.set(i,t);
   }catch{persisted=false}
   id('body').innerHTML=`
    <p class="vm-small">确认两年都存在的硬化地物再排除。保留新增施工、植被消失及难辨的混合像元。两图同步，筛选仅作用于当前单元。</p>
    <div class="vm-bar">
      <label>工具<select id="vm-tool"><option value="poly">圈选多边形</option><option value="pixel">单格切换</option></select></label>
      <label>排除原因<select id="vm-why">${reasons.map(t=>'<option>'+t+'</option>').join('')}</select></label>
      <button id="vm-done" class="primary">完成圈选</button>
      <button id="vm-undo" class="secondary">撤销</button><button id="vm-clear" class="secondary">全部恢复</button>
      <label id="vm-baselabel" style="display:none"><input type="checkbox" id="vm-base">左图换底图</label>
      <label>NDVI 透明度<input type="range" id="vm-alpha" min="0" max="100" value="100"><span id="vm-pct">100%</span></label>
      <label><input type="checkbox" id="vm-grid" checked>10 m 网格</label>
    </div>
    <div class="vm-duo">${dates.map((d,k)=>`<div class="vm-pane"><div class="vm-cap">${esc(d)} <small>Sentinel-2 · 真彩色 + NDVI</small></div><canvas id="vm-c${k}" aria-label="${esc(d)} 目视筛选"></canvas></div>`).join('')}</div>
    <p id="vm-bnote" hidden>左图为金鸡湖定位底图，拍摄日期未核实。NDVI 仍取左侧原日期。请切回两期影像确认后再排除。</p>
    <p class="vm-small">灰色为范围外，白点为缺测，红叉为已排除。降低透明度可叠加单景 NDVI，棕色偏低、绿色偏高。<span id="vm-hover"></span></p>
    <div id="vm-msg" role="status"></div>
    <div class="vm-footer"><span id="vm-count"></span><span class="vm-small">筛选前 → 筛选后 · 累计范围 · ${isAlt?'原选、当前单景及中位数共同位置':'原六组共同位置'}</span></div>
    <div class="vm-table"><table><thead><tr><th>宽度</th><th>共同 / 候选</th>${names.map(n=>'<th>'+n+'</th>').join('')}<th>筛后质量</th></tr></thead><tbody id="vm-rows"></tbody></table></div>
    <div class="vm-footer"><span id="vm-save" class="vm-small"></span><div class="vm-actions"><button class="secondary" id="vm-geo">导出排除区 GeoJSON</button><button class="primary" id="vm-csv">导出前后对照 CSV</button></div></div>
    <details class="vm-small"><summary>计算方法与使用限制</summary>原选 ${esc(r.originalDates.join(' / '))}。像元中心落在圈内即排除，按整格 10 m 计算。两个年份和三个宽度同步复用同一单元的排除位置，换日期后也保留。共同像元数除以剩余候选数为筛后覆盖率，至少 30 个且覆盖率 ≥ 60% 才达标。达标只描述保留区域，无法补足原范围的缺测。此处不改主页统计或原 JSON。仅在本浏览器本地保存，请单独导出。导出的 GeoJSON 每个要素表示一个被排除的像元。</details>`;
   const updateLab=attachReviewLab({e,r,u,masks,id,box,reasonList:reasons,getRemoved:()=>excluded,applyMask:q=>commit(q,'已导入排除位置。'),isDrawing:()=>points.length>0,selected:width,selectedDates:dates});
   const canvases=[id('c0'),id('c1')],size=Math.max(10,Math.floor(1350/Math.max(nx,ny)));
   for(const c of canvases){c.width=nx*size;c.height=ny*size}
   const tell=t=>id('msg').textContent=t;
   // Map local UTM grid to the same Web Mercator image bounds as Leaflet.
   let backdrop=null;
   if(demo?.basemap){
     const [[south,west],[north,east]]=demo.basemap.bounds;
     const merc=lat=>Math.asinh(Math.tan(lat*Math.PI/180));
     const at=(x,y)=>{const [lon,lat]=s.toLonLat(x,y);return [(lon-west)/(east-west),(merc(north)-merc(lat))/(merc(north)-merc(south))]};
     const corners=[at(0,0),at(nx,0),at(0,ny),at(nx,ny)];
     if(corners.every(a=>a.every(v=>v>=0&&v<=1))){
       const image=new Image();
       image.onload=()=>{
         if(!box.open||canvases[0]!==id('c0'))return;
         const [[x,y],[x1,y1],[x2,y2]]=corners.map(([u,v])=>[u*image.width,v*image.height]);
         const mat=new DOMMatrix([(x1-x)/canvases[0].width,(y1-y)/canvases[0].width,(x2-x)/canvases[0].height,(y2-y)/canvases[0].height,x,y]).inverse();
         backdrop={image,mat};id('baselabel').style.display='flex';
       };
       image.src='data/jinji-basemap.png';
     }
   }
   id('base').onchange=()=>{
     const on=id('base').checked;
     id('bnote').hidden=!on;
     box.querySelector('.vm-cap').textContent=on?'金鸡湖定位底图 · 仅供参考':dates[0]+'  ·  Sentinel-2 真彩色 + NDVI';
     draw();
   };
   const tip=()=>tell(id('tool').value==='poly'?'沿地物边缘点击至少 3 个点，再点「完成圈选」。两幅图均可操作。':'点击范围内的网格排除，再点一次可恢复。');
   const pixel=i=>[i%nx,Math.floor(i/nx)];
   function draw(){
     const alpha=1-Number(id('alpha').value)/100;id('pct').textContent=id('alpha').value+'%';
     canvases.forEach((canvas,k)=>{
       const c=canvas.getContext('2d'); c.imageSmoothingEnabled=false;
       if(k===0&&backdrop&&id('base').checked){
         c.save();c.imageSmoothingEnabled=true;c.setTransform(backdrop.mat);c.drawImage(backdrop.image,0,0);c.restore();
       }else c.drawImage(imgs[k],0,0,canvas.width,canvas.height);
       c.save();c.scale(size,size);c.lineWidth=.035;
       for(let i=0;i<e.candidate.length;i++){
         const [x,y]=pixel(i),rgb=alpha&&ndviColor(e.images[k].ndvi[i]);
         if(rgb){c.fillStyle='rgba('+rgb.join(',')+','+alpha+')';c.fillRect(x,y,1,1)}
         if(!e.candidate[i]){c.fillStyle='rgba(220,226,223,.71)';c.fillRect(x,y,1,1);continue}
         if(id('grid').checked){c.strokeStyle='#10272570';c.strokeRect(x,y,1,1)}
         if(!e.common[i]){c.fillStyle='white';c.beginPath();c.arc(x+.5,y+.5,.12,0,2*Math.PI);c.fill()}
         if(excluded.has(i)){
           c.fillStyle='rgba(166,29,25,.52)';c.fillRect(x,y,1,1);
           c.strokeStyle='#fff0de';c.lineWidth=.075;c.beginPath();c.moveTo(x+.2,y+.2);c.lineTo(x+.8,y+.8);c.moveTo(x+.8,y+.2);c.lineTo(x+.2,y+.8);c.stroke();c.lineWidth=.035
         }
       }
       c.lineWidth=.085;c.strokeStyle='#fff49b';
       for(const i of masks[2]){
         const [x,y]=pixel(i);
         for(const [dx,dy,x1,y1,x2,y2] of [[-1,0,0,0,0,1],[1,0,1,0,1,1],[0,-1,0,0,1,0],[0,1,0,1,1,1]]){
           if(x+dx>=0&&x+dx<nx&&e.candidate[i+dx+dy*nx])continue;
           c.beginPath();c.moveTo(x+x1,y+y1);c.lineTo(x+x2,y+y2);c.stroke()
         }
       }
       if(hover>=0){const [x,y]=pixel(hover);c.strokeStyle='#06ffff';c.strokeRect(x,y,1,1)}
       if(points.length){
         c.strokeStyle='#18fff0';c.fillStyle='#19e0f23d';c.beginPath();
         points.forEach(([x,y],j)=>j?c.lineTo(x,y):c.moveTo(x,y));c.closePath();c.fill();c.stroke();
         c.fillStyle='#072f36';for(const [x,y] of points){c.beginPath();c.arc(x,y,.17,0,2*Math.PI);c.fill();c.stroke()}
       }
       c.restore();
     });
     id('done').disabled=points.length<3;id('csv').disabled=points.length>0;id('clear').disabled=!excluded.size&&!points.length;
     id('undo').disabled=!undo.length&&!points.length;id('geo').disabled=!excluded.size||points.length>0;
   }
   const cover=q=>q.total?(100*q.n/q.total).toFixed(1)+'%':'—';
   function refresh(){
     const counts=reasons.map(t=>[t,[...excluded.values()].filter(x=>x===t).length]).filter(x=>x[1]);
     id('count').textContent='排除 '+excluded.size+' / '+masks[2].length+' 格  '+counts.map(x=>x.join(' ')).join(' · ');
     id('rows').innerHTML=base.map((b,j)=>{
       const q=stats(j,excluded),w=(j+1)*50;
       return `<tr class="${w===width?'vm-selected':''}"><td>${w} m</td><td>${b.n}/${b.total} → ${q.n}/${q.total}</td>${q.deltas.map((x,k)=>'<td>'+value(b.deltas[k])+' → <b>'+value(x)+'</b></td>').join('')}<td class="${q.ok?'':'vm-warn'}">${cover(q)} · ${q.ok?'达标':'不足'}</td></tr>`
     }).join('');
     updateLab();id('save').textContent=persisted?'仅保存本机筛选记录，主页保留原结果。':'本机存储不可用，请在关闭前导出。';
     draw();
   }
   function commit(next,msg,remember=true){
     if(remember){undo.push(excluded);if(undo.length>100)undo.shift()}
     points=[];excluded=next;
     try{if(next.size)localStorage.setItem(key,JSON.stringify([...next]));else localStorage.removeItem(key);persisted=true}catch{persisted=false}
     refresh();tell(msg)
   }
   function location(c,ev){
     const b=c.getBoundingClientRect(),x=(ev.clientX-b.left)/b.width*nx,y=(ev.clientY-b.top)/b.height*ny;
     return [x,y,Math.floor(x)+Math.floor(y)*nx];
   }
   for(const c of canvases){
     c.onclick=ev=>{
       const [x,y,i]=location(c,ev);
       if(id('tool').value==='pixel'){
         if(id('base').checked){id('base').click();tell('已切回两期影像，确认后请再次点击网格。');return}
         if(!e.candidate[i])return tell('仅能选择黄线内的候选位置。');
         const next=new Map(excluded),restore=next.has(i);
         if(restore)next.delete(i);else next.set(i,id('why').value);
         commit(next,restore?'已恢复 1 格。':'已排除 1 格，两年同步。');
       }else{
         points.push([x,y]);draw();tell('已标 '+points.length+' 个点。'+(points.length<3?'请继续点击。':'点「完成圈选」排除圈内的候选格。'))
       }
     };
     c.onpointermove=ev=>{
       const [,,i]=location(c,ev);if(i===hover)return;hover=i;
       id('hover').textContent='  '+(excluded.get(i)||(!e.candidate[i]?'范围外':e.common[i]?'共同有效':'缺测'))+' · NDVI '+e.images.map(img=>value(img.ndvi[i])).join(' / ');draw();
     };
     c.onpointerleave=()=>{hover=-1;id('hover').textContent='';draw()};
   }
   id('done').onclick=()=>{
     if(id('base').checked){id('base').click();tell('已切回两期影像核对，确认后请再次点「完成圈选」。');return}
     const polygon=new Path2D();points.forEach(([x,y],i)=>i?polygon.lineTo(x,y):polygon.moveTo(x,y));polygon.closePath();
     const c=canvases[0].getContext('2d'),next=new Map(excluded);
     for(const i of masks[2]){
       const [x,y]=pixel(i);
       if(!next.has(i)&&c.isPointInPath(polygon,x+.5,y+.5,'evenodd'))next.set(i,id('why').value);
     }
     if(next.size===excluded.size){points=[];draw();return tell('圈内没有新的候选格中心，请重新圈选。')}
     commit(next,'新增排除 '+(next.size-excluded.size)+' 格，按网格中心判断。')
   };
   id('undo').onclick=()=>{
     if(points.length){points.pop();draw();tip()}else if(undo.length)commit(undo.pop(),'已撤销上次操作。',false)
   };
   id('clear').onclick=()=>commit(new Map(),'已恢复原始统计，可撤销。');
   id('tool').onchange=()=>{points=[];tip();draw()};
   id('alpha').oninput=draw;id('grid').onchange=draw;
   id('geo').onclick=()=>{
     const features=[...excluded].map(([i,reason])=>{
       const [x,y]=pixel(i),ring=[[x,y],[x,y+1],[x+1,y+1],[x+1,y],[x,y]].map(p=>s.toLonLat(...p));
       return {type:'Feature',properties:{unit:u.id,epsg:e.epsg,bounds:e.bounds,years:r.years,gridIndex:s.globalIdx[i],reason,dates:dates.join('/'),common:e.common[i]},geometry:{type:'Polygon',coordinates:[ring]}};
     });
     download(u.id+'-目视排除像元.geojson',JSON.stringify({type:'FeatureCollection',features}),'application/geo+json');
   };
   id('csv').onclick=()=>{
     const rows=[['单元','原选前期','原选后期','当前前期','当前后期','累计宽度m','方法','筛前共同数','筛前候选数','筛前变化','排除格数','筛后共同数','筛后候选数','筛后覆盖率','筛后变化','筛后质量','排除原因和格数']];
     base.forEach((b,j)=>{
       const q=stats(j,excluded);
       const reasonsHere=reasons.map(t=>[t,masks[j].filter(i=>excluded.get(i)===t).length]).filter(x=>x[1]).map(x=>x.join(' ')).join(' / ');
       names.forEach((name,k)=>rows.push([u.id,...r.originalDates,...dates,(j+1)*50,name,b.n,b.total,b.deltas[k],b.total-q.total,q.n,q.total,cover(q),q.deltas[k],q.ok?'达标':'不足',reasonsHere]));
     });
     const cell=x=>{let v=String(x??'');if(typeof x==='string'&&/^[=+@-]/.test(v))v="'"+v;return '"'+v.replaceAll('"','""')+'"'};
     download(u.id+'-目视筛选对照.csv','\ufeff'+rows.map(row=>row.map(cell).join(',')).join('\r\n'),'text/csv;charset=utf-8')
   };
   refresh();tip();
 }
})();
