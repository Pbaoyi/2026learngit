/* CityDNA · spatial views. All statistics and city attributes come from /api/catalog. */
(() => {
  'use strict';
  const mint = '#53e4c3', gold = '#ffca79', ink = '#edf6fc', dim = '#94aabd';
  const colors = ['#81b6ff', mint, '#c8a2ff', gold];
  const modes = {national:'片区飞线图', vector:'高德矢量图', satellite:'高德卫星图', mantel:'Mantel 距离衰减与同城裂变'};
  const esc = x => String(x).replace(/[&<>"']/g, ch => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[ch]));
  const fmt = (value,n=2) => value.toFixed(n);
  const km = p => fmt(p.geo_km, p.geo_km<10 ? 2 : 0) + ' km';
  const pct = n => fmt(100*n,1) + '%';
  const cssColor = c => colors[c.cluster_id-1];
  const coords = c => [c.lon,c.lat];
  const heading = (spot, title) => '<div class="at-kicker">'+spot+'</div><h3>'+title+'</h3>';
  const duet = (p,index) => esc(index.get(p.a).name) + ' ↔ ' + esc(index.get(p.b).name);
  const dot = (color, name) => '<span><i style="background:'+color+'"></i>'+name+'</span>';
  const point = (c,pos) => ({name:c.name,cid:c.id,value:pos(c),itemStyle:{color:cssColor(c),opacity:.94}});
  const view = {animation:false,textStyle:{fontFamily:'system-ui, "Microsoft YaHei", sans-serif',color:ink}};
  const tip = formatter => ({
    trigger:'item',confine:true,backgroundColor:'#0c1927f5',borderColor:'#37556b',padding:[9,13],
    textStyle:{fontSize:12,color:ink},extraCssText:'box-shadow:0 8px 28px #010a1880;line-height:1.8',formatter
  });
  const axis = (name,gap,extra={}) => ({
    type:'value',name,nameGap:gap,nameLocation:'middle',nameTextStyle:{color:dim,fontSize:11},
    axisLine:{show:true,onZero:false,lineStyle:{color:'#355166'}},axisTick:{show:false},
    axisLabel:{color:dim,fontSize:10,hideOverlap:true},splitLine:{lineStyle:{type:'dashed',color:'#243849'}},...extra
  });
  const marker = (c,pos,extra={}) => ({
    type:'scatter',silent:true,z:8,symbolSize:20,data:[pos(c)],
    itemStyle:{color:'transparent',borderColor:ink,borderWidth:1.7,opacity:1},
    label:{show:true,formatter:()=>c.city,position:'top',color:ink,fontSize:12,fontWeight:600,
      backgroundColor:'#0a1626dd',borderRadius:4,padding:[4,6]},...extra
  });

  function pcaView(d,chosen) {
    const [x,y] = d.pca.variance_ratio, pos = c => c.pca;
    return {...view,grid:{left:51,right:23,top:40,bottom:54},
      tooltip:tip(p=>esc(p.name)+'<br>Ward 组 '+d.cities[p.dataIndex].cluster_id+'<br>PC1 '+fmt(p.value[0])+'　PC2 '+fmt(p.value[1])),
      xAxis:axis('PC1  ·  '+pct(x),31,{min:v=>Math.floor(v.min-.35),max:v=>Math.ceil(v.max+.35)}),
      yAxis:axis('PC2  ·  '+pct(y),30,{min:v=>Math.floor(v.min-.25),max:v=>Math.ceil(v.max+.65)}),
      series:[{type:'scatter',symbolSize:11,emphasis:{scale:1.5},data:d.cities.map(c=>point(c,pos))},marker(chosen,pos)]
    };
  }

  function chinaView(d,index,chosen) {
    const lines = chosen.twins.map(t=>({coords:[coords(chosen),coords(index.get(t.id))],cid:t.id,name:t.name}));
    return {...view,
      tooltip:tip(p=>esc(p.name)),
      grid:{left:55,right:30,top:38,bottom:52},
      xAxis:axis('经度 (°E)',32,{min:v=>Math.floor(v.min-3),max:v=>Math.ceil(v.max+3)}),
      yAxis:axis('纬度 (°N)',34,{min:v=>Math.floor(v.min-2),max:v=>Math.ceil(v.max+3)}),
      series:[
        {type:'lines',coordinateSystem:'cartesian2d',data:lines,z:3,
          lineStyle:{color:mint,width:1.6,opacity:.9,curveness:.25},
          emphasis:{lineStyle:{width:3}},symbol:['none','arrow'],symbolSize:6},
        {type:'scatter',coordinateSystem:'cartesian2d',symbolSize:8,z:4,data:d.cities.map(c=>point(c,coords)),
          itemStyle:{borderColor:'#132638',borderWidth:.8},emphasis:{scale:1.8}},
        marker(chosen,coords,{coordinateSystem:'cartesian2d'})
      ]
    };
  }

  function mantelView(d,index) {
    const {fit} = d.mantel;
    const far = new Set(d.far_twins.map(p=>p.a+'|'+p.b));
    const other = d.pairs.filter(p=>!p.same_city && !far.has(p.a+'|'+p.b));
    const xmax = Math.ceil(Math.max(...d.pairs.map(p=>p.geo_km))/500)*500;
    const dots = (pairs,color,symbolSize,z,symbol='circle') => ({
      type:'scatter',symbolSize,symbol,z,itemStyle:{color,opacity:z===1 ? .5 : 1,borderColor:'#091623',borderWidth:z===1?0:1},
      emphasis:{scale:1.6},data:pairs.map(p=>({value:[p.geo_km,p.mahalanobis],pair:p}))
    });
    return {...view,grid:{top:18,bottom:57,left:52,right:30},
      tooltip:tip(x=>{const p=x.data.pair;return duet(p,index)+'<br>地理距离 '+km(p)+'　马氏距离 '+fmt(p.mahalanobis,3)+'<br>点击对比两个片区'}),
      xAxis:axis('WGS84 地理距离（km）',34,{min:0,max:xmax,splitNumber:5}),
      yAxis:axis('8 维 DNA 马氏距离',30,{min:0}),
      series:[
        dots(other,'#81afe6',6,1),
        {type:'line',silent:true,z:2,symbol:'none',lineStyle:{color:ink,width:1.6,type:'dashed',opacity:.85},
          data:[0,xmax].map(x=>[x,fit.intercept+x*fit.slope_per_km])},
        dots(d.far_twins,mint,12,4),dots(d.same_city,gold,14,5,'diamond')
      ]
    };
  }

  function methods(d) {
    const {moran,features} = d;
    const rows = features.map(f=>{
      const m=moran.features[f.key];
      return '<tr><th>'+esc(f.label)+'</th><td>'+fmt(m.I,3)+'</td><td>'+fmt(m.p,3)+'</td><td'+(m.q_bh<.05?' class="at-good"':'')+'>'+fmt(m.q_bh,3)+'</td></tr>';
    }).join('');
    const scales = d.sensitivity.map(s=>'<tr><th>'+esc(features.find(f=>f.key===s.metric).label)+'</th><td>'+s.width_a_m/1000+' ↔ '+s.width_b_m/1000+'</td><td>'+fmt(s.rho,3)+'</td><td>'+fmt(s.p_exact,4)+'</td></tr>').join('');
    return '<details class="at-method"><summary>空间自相关与尺度敏感性 <span>Moran’s I · MAUP</span></summary>'+
      '<div class="at-cols"><section><h3>哪些指标空间相近？</h3><p>'+esc(moran.weights)+'。置换 '+moran.permutations+' 次，着色项经 BH 校正后 q &lt; 0.05。</p>'+
      '<table><thead><tr><th>指标</th><th>Moran’s I</th><th>p</th><th>q</th></tr></thead><tbody>'+rows+'</tbody></table></section>'+
      '<section><h3>改变窗口，排序还稳定吗？</h3><p>'+d.sensitivity[0].n+' 个片区的跨尺度 Spearman 秩相关，精确检验遍历 '+d.sensitivity[0].permutations+' 种排列。结果仅适用于这批片区。</p>'+
      '<table><thead><tr><th>指标</th><th>边长 km</th><th>ρ</th><th>p</th></tr></thead><tbody>'+scales+'</tbody></table></section></div></details>';
  }

  function overview(d) {
    const groups = d.ward.clusters.map(g=>dot(colors[g.id-1],'组 '+g.id+' · '+g.n)).join('');
    const select = d.cities.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join('');
    const variance = d.pca.variance_ratio[0]+d.pca.variance_ratio[1];
    return '<div class="at-cols"><section class="at-panel"><div class="at-cap"><div>'+heading('01  /  FEATURE SPACE','PCA 特征空间')+'</div><span>解释 '+pct(variance)+' 方差</span></div>'+
      '<div class="at-legend" aria-label="Ward 聚类">'+groups+'</div>'+
      '<div class="at-plot at-pca" role="img" aria-label="前两主成分的样本散点图"></div>'+
      '<p>点击圆点联动地图。颜色来自 '+d.features.length+' 维标准化特征的 Ward 聚类，二维投影只呈现部分差异。</p></section>'+
      '<section class="at-panel"><div class="at-cap"><div>'+heading('02  /  GEOGRAPHY','地理位置')+'</div>'+
      '<select aria-label="选择焦点片区" class="at-choose">'+select+'</select></div>'+
      '<div class="at-mapbox"><div class="at-plot at-map"></div><div class="at-status" role="status" hidden></div></div>'+
      '<div class="at-caption"></div></section></div><div class="at-focus"></div>';
  }

  function focusDetails(c) {
    return '<div><div class="at-kicker">FOCUS  /  WARD '+c.cluster_id+'</div><h3>'+esc(c.name)+'</h3><p>PC1 '+fmt(c.pca[0])+'　PC2 '+fmt(c.pca[1])+'</p></div>'+
      c.twins.map((t,i)=>'<button type="button" data-at-pair="'+esc(c.id)+'|'+esc(t.id)+'">'+
        '<span>0'+(i+1)+'　'+esc(t.name)+'</span><small>'+km(t)+'　马氏距离 '+fmt(t.mahalanobis)+'　对比 ↗</small></button>').join('');
  }

  function mantelPanel(d,index) {
    const {mantel:m}=d;
    const list=(title,pairs,cl)=>'<div class="at-list '+cl+'"><h3>'+title+'</h3>'+pairs.map(p=>'<button type="button" data-at-pair="'+esc(p.a)+'|'+esc(p.b)+'">'+
      '<span>'+duet(p,index)+'</span><small>'+km(p)+'　马氏距离 '+fmt(p.mahalanobis)+'　↗</small></button>').join('')+'</div>';
    const stat=(name,num)=>'<div><small>'+name+'</small><strong>'+num+'</strong></div>';
    return '<div class="at-cols at-mantel"><section class="at-panel">'+heading('01  /  MANTEL TEST','相隔越远，城市形态越不同吗？')+
      '<div class="at-metrics">'+stat('片区配对',m.pairs)+stat('Mantel r',fmt(m.r,3))+stat('双侧 p',fmt(m.p,4))+stat('线性 R²',fmt(m.fit.r2,3))+'</div>'+
      '<div class="at-legend">'+dot('#81afe6','其他配对')+dot(mint,'异地双胞胎')+dot(gold,'同城双样本')+'<span>┄　线性拟合</span></div>'+
      '<div class="at-plot at-decay" role="img" aria-label="地理距离与马氏距离散点图"></div>'+
      '<p>每增加 1,000 km，拟合的马氏距离'+(m.fit.slope_per_km>0?'增加':'减少')+' '+fmt(Math.abs(m.fit.slope_per_km)*1000,3)+'。配对共享样本，双侧 p 值来自同步置换矩阵行列 '+m.permutations.toLocaleString('zh-CN')+' 次。相关性不能说明因果。</p></section>'+
      '<section class="at-panel">'+heading('02  /  PAIRS','选一对片区，查看异同')+
      '<p>点击图中的点或下方配对，进入双胞胎对比。</p>'+
      list('异地双胞胎 · 相隔超过 1,000 km',d.far_twins,'at-far')+
      list('同城裂变 · 同一城市的两个片区',d.same_city,'at-same')+'</section></div>';
  }
  function tileStyle(satellite) {
    const hosts=satellite?'webst':'webrd', format=satellite?'style=6':'lang=zh_cn&size=1&scale=1&style=8';
    const tiles=['01','02','03'].map(i=>'https://'+hosts+i+'.is.autonavi.com/appmaptile?'+format+'&x={x}&y={y}&z={z}');
    return {version:8,sources:{amap:{type:'raster',tiles,tileSize:256,minzoom:3,maxzoom:18,attribution:'© 高德地图'}},
      layers:[{id:'amap',source:'amap',type:'raster'}]};
  }

  function mount(root,d,{id,mode='national',onTwins}={}) {
    const index = new Map(d.cities.map(c=>[c.id,c]));
    let chosen = index.get(id)||d.cities[0];
    let pca,china,decay,map,pin,timer,disposed=false;
    const $ = s=>root.querySelector(s);
    const compare = (a,b)=>{if(index.has(a)&&index.has(b)) onTwins(a,b)};
    if(!Object.hasOwn(modes,mode)) mode='national';
    const buttons = Object.entries(modes).map(([v,name])=>'<button type="button" data-at-mode="'+v+'">'+name+'</button>').join('');
    root.innerHTML='<div class="at-shell"><div class="at-top"><h2>城市 DNA 星系</h2><div class="at-tools">'+buttons+'</div></div>'+
      '<div class="at-stage"></div>'+methods(d)+'</div>';
    const stage = $('.at-stage');
    function clearMaps() {
      clearTimeout(timer);
      const old=map; map=null;
      if(pin) pin.remove();
      if(old) old.remove();
      if(china) china.dispose();
      pin=china=null;
    }
    function reset() {
      clearMaps();
      if(pca) pca.dispose();
      if(decay) decay.dispose();
      pca=decay=null;
      stage.replaceChildren();
    }
    function resize() {
      if(disposed) return;
      for(const v of [pca,china,decay,map]) if(v) v.resize();
    }
    const observer=new ResizeObserver(resize);
    observer.observe(stage);
    const choosePoint = e=>{if(e.data && e.data.cid) focus(e.data.cid)};
    function updateFocus() {
      $('.at-choose').value=chosen.id;
      $('.at-focus').innerHTML=focusDetails(chosen);
      pca.setOption(pcaView(d,chosen),true);
      if(china) {
        china.setOption(chinaView(d,index,chosen),true);
      }
      if(map) {
        pin.setLngLat(chosen.gcj);
        map.jumpTo({center:chosen.gcj,zoom:13.7});
      }
      const link='https://uri.amap.com/marker?position='+chosen.gcj.join(',')+'&name='+encodeURIComponent(chosen.name)+'&src=citydna&coordinate=gaode';
      const note=mode==='national'?'WGS84 经纬度示意。连线指向形态最相近的三个异城片区。':
        '高德地图 · GCJ-02　'+fmt(chosen.gcj[0],4)+'°E　'+fmt(chosen.gcj[1],4)+'°N';
      $('.at-caption').innerHTML='<p>'+note+'</p><a target="_blank" rel="noopener noreferrer" href="'+esc(link)+'">在高德打开 ↗</a>';
    }
    function focus(cid) {
      if(index.has(cid)) {chosen=index.get(cid);updateFocus()}
    }
    function loadAmap(el) {
      const status=$('.at-status');
      status.hidden=false;status.textContent='正在加载高德地图…';
      let loaded=false,active;
      function fallback() {
        if(disposed || map!==active || loaded) return;
        show('national','高德底图暂不可用，已切回本地飞线图。');
      }
      try {
        active=new window.maplibregl.Map({container:el,style:tileStyle(mode==='satellite'),center:chosen.gcj,
          zoom:13.7,minZoom:3,maxZoom:18,attributionControl:true,renderWorldCopies:false});
        map=active;
        const spot=document.createElement('span');
        spot.className='at-pin';spot.setAttribute('aria-label','所选片区中心');
        pin=new window.maplibregl.Marker({element:spot}).setLngLat(chosen.gcj).addTo(map);
        map.addControl(new window.maplibregl.NavigationControl({showCompass:false}),'top-right');
        map.on('sourcedata',e=>{
          if(map!==active || e.sourceId!=='amap' || !e.tile || e.tile.state!=='loaded') return;
          loaded=true;clearTimeout(timer);status.hidden=true;
        });
        map.on('error',()=>{
          if(map!==active || !loaded) return;
          status.hidden=false;status.textContent='部分瓦片未加载，可切回片区飞线图。';
        });
        timer=setTimeout(fallback,9500);
      } catch (_) {
        show('national','当前环境无法加载高德底图，已切回本地飞线图。');
      }
    }
    function show(next,notice='') {
      reset();mode=next;
      for(const b of root.querySelectorAll('[data-at-mode]')) b.setAttribute('aria-pressed',String(b.dataset.atMode===mode));
      if(mode==='mantel') {
        stage.innerHTML=mantelPanel(d,index);
        decay=echarts.init($('.at-decay'));
        decay.setOption(mantelView(d,index));
        decay.on('click',e=>{const p=e.data && e.data.pair;if(p) compare(p.a,p.b)});
        return;
      }
      stage.innerHTML=overview(d);
      pca=echarts.init($('.at-pca'));
      pca.on('click',choosePoint);
      const el=$('.at-map');
      if(mode==='national') {
        china=echarts.init(el);
        china.on('click',choosePoint);
        if(notice) {
          const status=$('.at-status');
          status.hidden=false;status.textContent=notice;
          timer=setTimeout(()=>{status.hidden=true},6000);
        }
      } else {
        loadAmap(el);
        if(mode!==next) return;
      }
      updateFocus();
    }
    function click(event) {
      const button=event.target.closest('button');
      if(!button || !root.contains(button)) return;
      const {atMode,atPair}=button.dataset;
      if(atMode && mode!==atMode) show(atMode);
      if(atPair) compare(...atPair.split('|'));
    }
    function change(event) {if(event.target.matches('.at-choose')) focus(event.target.value)}
    function dispose() {
      disposed=true;
      root.removeEventListener('click',click);
      root.removeEventListener('change',change);
      observer.disconnect();reset();root.replaceChildren();
    }
    root.addEventListener('click',click);
    root.addEventListener('change',change);
    try {show(mode)} catch (e) {dispose();throw e}
    return dispose;
  }
  window.CityAtlas = {mount};
})();
