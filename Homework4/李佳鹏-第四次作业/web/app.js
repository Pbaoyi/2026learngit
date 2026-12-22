(() => {
  'use strict';
  const bands = [
    ['water','水系荧光','wave','#55d7ed','MNDWI','Sentinel-2','亮青色标出可能的水面。先看河流是弯曲穿城、交织成网，还是沿着城区边缘展开。'],
    ['veg','红外植被','leaf','#ff97af','CIR','B08 · B04 · B03','近红外波段显示为红色。连片的红色常对应茂密植被，试着找出公园、农田或山林。'],
    ['dem','地形起伏','mount','#ffca79','DEM','Copernicus · 30 m','沿着光影寻找山脊和谷地。每幅图单独拉伸高程，颜色只适合判断本地的相对起伏。'],
    ['streets','路网肌理','grid','#9ec3ff','OSM','路网方向','观察街道是否沿少数方向排列。玫瑰图的长瓣指向道路集中的方向，规整度越高，方向越集中。'],
    ['truecolor','真彩底牌','globe','#b4ecc8','RGB','B04 · B03 · B02','这张图接近肉眼看到的颜色。结合河岸轮廓、街区大小和建筑分布，再找找你熟悉的地标。']
  ];
  // Pure transition rules shared by the UI and the offline regression check.
  function advance(state, index, solved=false) {
    if (solved) return {at:4, unlocked:4};
    if (!Number.isInteger(index) || index<0 || index>4 || index>state.unlocked+1) return state;
    return {at:index,unlocked:Math.max(index,state.unlocked)};
  }
  const initial=()=>({at:0,unlocked:0});
  if (typeof module!=='undefined' && module.exports) {
    module.exports={initial,advance,bands}; return;
  }
  const $=id=>document.getElementById(id);
  const el=(tag,css='',value='')=>{
    const n=document.createElement(tag);
    n.className=css; n.textContent=value; return n;
  };
  function button(label,action,css='g-secondary') {
    const b=el('button',css,label); b.type='button'; b.onclick=action; return b;
  }
  const num=n=>String(n).padStart(2,'0');
  let token=0, count=0, previous='', round=null, state=initial(), closed=false, busy=false;
  let tab='', cleanup=null, clearRose=null, attempts=[], catalog=null, imageReady=false;
  const packages=new Map();
  function loadLibrary(src) {
    if(!packages.has(src)) packages.set(src,new Promise((resolve,reject)=>{
      const script=document.createElement('script');
      script.onload=resolve;
      script.onerror=()=>{packages.delete(src);script.remove();reject(new Error('本地依赖加载失败'));};
      script.src=src;
      document.head.append(script);
    }));
    return packages.get(src);
  }
  async function api(path,payload) {
    const opts={cache:'no-store',signal:AbortSignal.timeout(22000)};
    if (payload!==undefined) Object.assign(opts,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const r=await fetch(path,opts);
    if(!r.ok) throw new Error(r.status===404?'本轮已过期，请换一座城。':'请求失败（'+r.status+'），请检查本机服务。');
    return r.json();
  }
  function message(e) {
    return e.name==='Error'?e.message:'连接中断，请检查本机服务后重试。';
  }
  function fail(value='') {
    $('error').hidden=!value; $('error').textContent=value;
  }
  function gate() {
    $('nextClue').disabled=!imageReady||busy;
    Array.from($('bands').children).forEach((b,i)=>{
      b.disabled=i>state.unlocked && (busy||!imageReady||i>state.unlocked+1);
    });
  }
  function lock(on) {
    busy=on;
    for(const id of ['query','submit','reveal']) $(id).disabled=on||!round;
    gate();
    $('submit').textContent=on&&round?'判定中…':'猜一猜';
    $('entry').setAttribute('aria-busy',String(on));
  }
  function preview(src,caption) {
    $('preview').src=src; $('preview').alt=caption; $('caption').textContent=caption;
    $('lightbox').showModal();
  }
  function openDisc() {
    if (!$('disc').hidden) preview($('disc').src,bands[state.at][1]+' · 3.6 km');
  }
  function paint(index,solved=false) {
    if (!round || (!solved && index>state.unlocked && (!imageReady||busy))) return;
    imageReady=false;
    state=advance(state,index,solved);
    const {at,unlocked}=state;
    const [band,title,,tone,source,description,detail]=bands[at];
    $('game').style.setProperty('--accent',tone);
    $('source').textContent=source; $('composite').textContent=description;
    $('clueTitle').textContent=title; $('explain').textContent=detail;
    $('step').textContent=num(at+1)+' / 05';
    $('number').textContent='LAYER '+num(at+1);
    $('nextClue').hidden=unlocked>=4;
    $('nextClue').firstChild.textContent=unlocked<4?'解锁下一条 · '+bands[unlocked+1][1]+' ':'';
    $('bands').replaceChildren(...bands.map(([code,label,icon,color],i)=>{
      const b=button('',()=>paint(i),'');
      b.dataset.band=code;
      b.style.setProperty('--tone',color);
      b.innerHTML='<svg aria-hidden="true"><use href="#'+icon+'"/></svg><span><i>'+(i+1)+'·</i>'+label+'</span>';
      b.setAttribute('aria-pressed',String(at===i));
      b.disabled=i>unlocked+1;
      b.title=b.disabled?'请先解锁前面的线索':i>unlocked?'解锁'+label:label;
      return b;
    }));
    gate();
    clearRose?.(); clearRose=null;
    $('streetRead').hidden=at!==3;
    if(at===3) {
      $('roadNumbers').textContent='方向熵 H　'+round.entropy.toFixed(3)+'\n规整度 Φ　'+round.grid_order.toFixed(3);
      clearRose=window.CityCharts.rose($('rose'),round.rose);
    }
    const disc=$('disc'),pending=$('loading');
    disc.hidden=true; $('zoom').disabled=true;
    pending.hidden=false; pending.textContent='正在读取影像…';
    disc.alt=title+' · 匿名影像';
    disc.onload=()=>{disc.hidden=false;pending.hidden=true;$('zoom').disabled=false;imageReady=true;gate();};
    disc.onerror=()=>{
      pending.textContent='切片未能加载';
      pending.append(document.createElement('br'),button('重新读取',()=>paint(at),'g-secondary'));
    };
    disc.src=round.tile_urls[band];
  }
  function discard() {
    clearRose?.(); clearRose=null;
    round=null; attempts=[]; state=initial(); closed=false; imageReady=false;
    $('query').value='';
    $('disc').onload=$('disc').onerror=null;
    $('disc').removeAttribute('src'); $('disc').hidden=true;
    $('zoom').disabled=true; $('loading').hidden=false; $('loading').textContent='正在读取影像…';
    for(const id of ['winner','finish','feedback','history','bands','source','composite','number','step','clueTitle','explain','roadNumbers'])
      $(id)?.replaceChildren();
    $('preview').removeAttribute('src'); $('preview').alt=''; $('caption').textContent='';
    $('streetRead').hidden=true;
    $('attempts').textContent='已猜 0 次'; $('entry').hidden=false; $('finish').hidden=true;
    $('nextClue').hidden=true;
    fail();lock(true);
  }
  async function start() {
    if ($('prize').open) $('prize').close();
    const ticket=++token;
    discard(); $('newRound').disabled=true;
    try {
      const result=await api('/api/round/new'+(previous?'?exclude='+encodeURIComponent(previous):''));
      if (ticket!==token) return;
      round=result; previous=round.round_id;
      $('roundNum').textContent=num(++count);
      paint(0);
      lock(false);
      if (count>1) window.scrollTo(0,0);
    } catch(e) {
      if(ticket!==token) return;
      fail(message(e)+' 点击“换一座城”重试。');
      $('loading').textContent='暂时无法开始本轮';
    } finally { if(ticket===token) $('newRound').disabled=false; }
  }
  function actions(city,withDetails=false) {
    const box=el('div','g-actions');
    if (withDetails) box.append(button('查看线索',()=>$('prize').showModal()));
    box.append(button('双胞胎对比',()=>navigate('twins',{id:city.id})),
      button('定位高德卫星地图',()=>navigate('atlas',{id:city.id,mode:'satellite'})),
      button('换一座城',start,'g-primary'));
    return box;
  }
  function solved(result) {
    closed=true;
    paint(4,true);
    const city=result.answer,win=result.status==='win';
    $('entry').hidden=true; $('finish').hidden=false;
    const summary=(win?'猜中了！':'答案揭晓')+' · 本轮猜测 '+result.attempts+' 次';
    $('finish').replaceChildren(el('div','g-achieved',summary),el('h2','',city.name),el('p','',city.fact),actions(city,true));
    const top=el('div','g-resultTop'), meta=el('div'), pic=el('img');
    pic.src=round.tile_urls.truecolor; pic.alt=city.name+' 真彩影像';
    pic.onclick=()=>preview(pic.src,pic.alt);
    const title=el('h2','',city.name);title.id='resultTitle';
    meta.append(el('div','g-achieved',summary),title,el('p','','卫星影像 · '+city.s2_date+'　EPSG '+city.epsg));
    top.append(pic,meta);
    const layers=el('div','g-photos');
    for(const [code,label] of bands.slice(0,3)) {
      const item=el('figure'), img=el('img');
      img.src=round.tile_urls[code]; img.alt=label;
      const open=button('',()=>preview(img.src,label),'');
      open.append(img);
      item.append(open,el('figcaption','',label));
      layers.append(item);
    }
    $('winner').replaceChildren(top,el('h3','','同一片区的遥感线索'),layers,
      el('h3','','城市彩蛋'),el('p','',city.fact),actions(city));
    $('prize').showModal();
  }
  function feedback(r,q) {
    $('attempts').textContent='已猜 '+r.attempts+' 次';
    const area=$('feedback');
    area.replaceChildren();
    if (r.status==='partial_city') {
      const opts=el('div','g-opts');
      for(const option of r.options) opts.append(button(option,()=>{if(!busy){$('query').value=option;send(option);}}));
      area.append(el('div','',r.message),opts);return;
    }
    if(r.status==='not_found'){area.textContent=r.message;return;}
    if(r.status==='win'||r.status==='reveal'){solved(r);return;}
    const km=r.distance_km.toLocaleString('zh-CN',{maximumFractionDigits:2});
    const where=km+' km · '+r.direction+(r.bearing_deg==null?'':' '+r.bearing_deg.toFixed(1)+'°');
    attempts.unshift(q+'　'+where);
    const line=el('div','',r.status==='outside_library'?q+' 在样本库外，目标距此':q+' 距目标');
    if(r.bearing_deg!=null) {
      const arrow=el('span','g-bearing','↑');
      arrow.style.transform='rotate('+r.bearing_deg+'deg)';line.append(arrow);
    }
    line.append(el('span','g-compass',' '+where));area.append(line);
    if(r.clues) {
      const chips=el('div','g-chips');
      const words={higher:'↑',lower:'↓',close:'≈'};
      const names=['绿度','水体','水系形状','硬化率','坡度','规整度','路网密度','断头路'];
      r.clues.forEach((clue,i)=>{
        const badge=el('span',clue.state,words[clue.state]+' '+names[i]);
        badge.title=q+'的'+clue.label+' · '+Number(clue.guess_value).toFixed(3)+' '+clue.unit;
        chips.append(badge);
      });
      area.append(chips,el('small','','目标相对所猜片区　↑ 较高　↓ 较低　≈ 相近'));
    }
    if(r.hint) area.append(el('div','g-tip','侦探锦囊 · '+r.hint));
    const history=el('details'),list=el('ol');
    for(const attempt of attempts) list.append(el('li','',attempt));
    history.append(el('summary','','本轮记录（'+attempts.length+'）'),list);
    $('history').replaceChildren(history);
    $('query').value='';
  }
  async function send(q) {
    if(busy||closed||!round) return;
    const ticket=token;
    const reveal=q===null;
    if(!reveal && !q) { $('query').focus();return; }
    lock(true); fail();
    try {
      const path='/api/round/'+round.round_id+(reveal?'/reveal':'/guess');
      const result=await api(path,reveal?{}:{query:q});
      if(ticket===token) feedback(result,q);
    } catch(e) { if(ticket===token) fail(message(e)); }
    finally {
      if(ticket===token) {
        lock(false);
        if (!closed && !reveal && window.innerWidth>=760) { $('query').focus();$('query').select(); }
      }
    }
  }
  async function navigate(next,params={}) {
    // Release the atlas registry, tile URLs and public catalog before a new blind game.
    if(next==='game' && tab && tab!=='game') {window.location.replace('/');return;}
    if($('prize').open) $('prize').close();
    const ticket=++token;
    cleanup?.(); cleanup=null;
    if(tab==='game') discard();
    tab=next;
    document.querySelectorAll('button[data-tab]').forEach(b=>{
      if(b.dataset.tab===tab) b.setAttribute('aria-current','page');
      else b.removeAttribute('aria-current');
    });
    const root=$('explore');
    $('game').hidden=tab!=='game';root.hidden=tab==='game';
    root.replaceChildren();window.scrollTo(0,0);
    if(tab==='game'){catalog=null;return start();}
    root.textContent='正在读取空间分析结果…';
    try {
      const [data]=await Promise.all([catalog||api('/api/catalog'),...(next==='atlas'?
        [loadLibrary('/assets/maplibre-gl.js')]:[])]);
      if(ticket!==token) return;
      catalog=data;root.replaceChildren();
      cleanup=tab==='twins'?
        window.CityCharts.mount(root,data,{...params,onMap:id=>navigate('atlas',{id,mode:'satellite'})}):
        window.CityAtlas.mount(root,data,{...params,onTwins:(id,otherId)=>navigate('twins',{id,otherId})});
    } catch(e) {
      if(ticket===token) root.replaceChildren(el('p','g-error','无法加载图表，请检查本地数据与前端库。'),button('重试',()=>navigate(next,params)));
    }
  }
  $('guessForm').onsubmit=e=>{e.preventDefault();send($('query').value.trim());};
  $('reveal').onclick=()=>send(null);
  $('newRound').onclick=start;
  $('nextClue').onclick=()=>paint(state.unlocked+1);
  $('zoom').onclick=$('disc').onclick=openDisc;
  $('helpBtn').onclick=()=>$('how').showModal();
  document.querySelectorAll('button[data-tab]').forEach(b=>b.onclick=()=>{if(b.dataset.tab!==tab) navigate(b.dataset.tab);});
  document.querySelectorAll('.g-modal').forEach(box=>{
    box.querySelector('.g-close').onclick=()=>box.close();
    box.addEventListener('click',e=>{
      if (e.target!==box) return;
      const r=box.getBoundingClientRect();
      if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom) box.close();
    });
  });
  api('/api/health').then(h=>{
    $('health').textContent=h.cities+' 城 · '+h.samples+' 片区'; $('health').classList.add('ready');
    $('health').title=['not_configured','network_disabled'].includes(h.geocoding)?'库外定位不可用':'本地样本服务已连接';
  }).catch(()=>{$('health').textContent='服务未连接';});
  navigate('game');
})();
