/* The catalog is requested by the parent only after leaving the anonymous round. */
(() => {
  'use strict';
  const mint = '#53e4c3', gold = '#ffca79', grid = '#32495e';
  const layers = [['water','水系荧光'],['veg','红外植被'],['dem','地形起伏'],
                  ['streets','路网肌理'],['truecolor','真彩底牌']];
  const shortLabel = {water_lsi:'水系形状', built_pct:'硬化率', road_density:'路网密度',
                      dead_end_pct:'断头路占比', grid_order:'规整度'};
  const tip = {trigger:'item', confine:true, renderMode:'richText', backgroundColor:'#13283a',
               borderColor:grid, textStyle:{color:'#edf6fc',fontSize:12}, transitionDuration:0};
  const fmt = (n, k = 1) => n.toLocaleString('zh-CN', {minimumFractionDigits:k, maximumFractionDigits:k});
  const roseScale = bins => Math.ceil(Math.max(...bins) / 5) * 5;

  function render(element, option) {
    const chart = echarts.init(element, null, {renderer:'svg'});
    chart.setOption(option);
    const observer = new ResizeObserver(() => {
      if (!chart.isDisposed() && element.clientWidth && element.clientHeight) chart.resize();
    });
    observer.observe(element);
    return () => { observer.disconnect(); chart.dispose(); };
  }

  function roseOption(bins, color, scale) {
    // Bin 0 spans 355°–5° around north. Sectors encode road length by radius.
    return {
      animation:false,
      tooltip:{...tip, formatter:p => p.dataIndex * 10 + '°  ·  ' + fmt(p.value, 2) + '%'},
      polar:{radius:'71%', center:['50%','50%']},
      angleAxis:{type:'category', startAngle:95, clockwise:true, boundaryGap:true,
        data:bins.map((_,i)=>i*10), axisLine:{show:false}, axisTick:{show:false},
        axisLabel:{interval:8, margin:4, fontSize:10, color:'#a8bed2',
          formatter:(_,i) => ['N','E','S','W'][i/9]}},
      radiusAxis:{min:0, max:scale, interval:scale/4, axisLabel:{show:false},
        axisLine:{show:false}, axisTick:{show:false}, splitLine:{lineStyle:{color:grid}}},
      series:[{type:'bar', coordinateSystem:'polar', data:bins, barWidth:'86%',
        itemStyle:{color}, emphasis:{itemStyle:{color:'#ffffff'}}}]
    };
  }

  function rose(element, bins, color = mint, scale = roseScale(bins)) {
    const peak = bins.indexOf(Math.max(...bins)) * 10;
    element.setAttribute('role','img');
    element.setAttribute('aria-label','道路方向玫瑰图。主轴 ' + peak + '° 与 ' + (peak+180) + '°，外圈 ' + scale + '%。');
    return render(element, roseOption(bins, color, scale));
  }

  function radarOption(features, cities) {
    const names = features.map(f => shortLabel[f.key] || f.label);
    return {
      animation:false,
      tooltip:{...tip, formatter:p => [p.name, ...names.map((n,i) => n + '   P' + fmt(p.value[i]))].join('\n')},
      radar:{
        center:['50%','50%'], radius:'68%', splitNumber:4, nameGap:8,
        indicator:names.map(name => ({name,min:0,max:100})),
        axisName:{color:'#c6d8e4', fontSize:11}, axisLine:{lineStyle:{color:grid}},
        splitLine:{lineStyle:{color:grid}}, splitArea:{areaStyle:{color:['#132639','#0e1e2e']}}
      },
      series:[{type:'radar', symbol:'circle', symbolSize:5,
        data:cities.map((c,i) => {
          const color = i ? gold : mint;
          return {name:c.name, value:features.map(f => c.pct_dna[f.key]), itemStyle:{color},
                  lineStyle:{color,width:2,type:i ? 'dashed' : 'solid'}, areaStyle:{color,opacity:0.12}};
        })
      }]
    };
  }

  function compare(data, a, b) {
    const i=data.ids.indexOf(a.id), j=data.ids.indexOf(b.id);
    const rank = data.features.map(f => ({label:f.label, gap:Math.abs(a.pct_dna[f.key]-b.pct_dna[f.key])}))
      .sort((x,y)=>x.gap-y.gap);
    return {score:data.similarity_pct[i][j], km:data.geo_km[i][j], distance:data.mahalanobis[i][j],
            euclidean:data.euclidean[i][j], closest:rank[0], farthest:rank[rank.length-1]};
  }

  function mount(root, data, {id, otherId, onMap} = {}) {
    const byId = new Map(data.cities.map(c => [c.id, c]));
    const first = data.far_twins[0];
    let a = byId.get(id) || byId.get(first.a);
    let b = byId.get(otherId) || (!id && byId.get(first.b));
    if (!b || a === b) b = byId.get(a.twins[0].id);
    let cleanups = [];
    let layer = 'water';
    const disc = code => `
      <div class="tw-side tw-${code}">
        <label><b>${code}</b><select aria-label="选择样本 ${code}"></select></label>
        <div class="tw-orbit">
          <img width="512" height="512" alt="">
          <span aria-hidden="true">N</span>
        </div>
        <div class="tw-foot"><time></time><button type="button" class="tw-map">地图定位 ↗</button></div>
      </div>`;
    root.innerHTML = `
      <section class="tw-view">
        <div class="tw-head">
          <h1>异地双胞胎寻亲</h1>
          <div class="tw-layers" role="group" aria-label="同步切换两个样本的图层"></div>
        </div>
        <div class="tw-card tw-main">
          <div class="tw-comparison">
            ${disc('A')}
            <div class="tw-score" aria-live="polite">
              <div class="tw-marker"></div>
              <strong></strong>
              <p class="tw-explain">形态相似度 · 全部 <span></span> 对样本的百分位</p>
              <dl>
                <div><dt>地理距离</dt><dd></dd></div>
                <div><dt>马氏距离</dt><dd></dd></div>
                <div><dt>欧氏距离</dt><dd></dd></div>
              </dl>
              <button class="tw-swap" type="button">⇄　交换样本</button>
            </div>
            ${disc('B')}
          </div>
          <div class="tw-best">
            <span>A 的异地近邻<small>按马氏距离排序</small></span>
          </div>
        </div>
        <div class="tw-charts">
          <section class="tw-card">
            <div class="tw-label"><h2>八维空间指纹</h2><span>样本百分位 · 0–100</span></div>
            <div class="tw-radar" role="img" aria-label="八项指标的百分位对比，完整数据见下方表格"></div>
            <div class="tw-legend"><span class="tw-A"></span><span class="tw-B"></span></div>
            <p class="tw-note"></p>
          </section>
          <section class="tw-card">
            <div class="tw-label"><h2>道路方向玫瑰图</h2><span class="tw-scale"></span></div>
            <div class="tw-roses">
              <div class="tw-A"><div class="tw-rose"></div><span></span><small></small></div>
              <div class="tw-B"><div class="tw-rose"></div><span></span><small></small></div>
            </div>
            <p>每 10° 一组，按路段长度双向计权。花瓣越长，该方向的道路越集中。两图使用相同的半径刻度。</p>
          </section>
        </div>
        <details class="tw-card tw-values">
          <summary>查看八项指标的原始值与百分位</summary>
          <div class="tw-scroll">
            <table>
              <thead><tr><th>指标</th><th>单位或符号</th><th class="tw-A">A 原始值</th><th class="tw-A">A 百分位</th><th class="tw-B">B 原始值</th><th class="tw-B">B 百分位</th></tr></thead>
              <tbody></tbody>
            </table>
          </div>
          <p>各指标按全部样本从小到大排名。马氏距离考虑指标之间的相关性，欧氏距离基于标准化后的八项指标。马氏距离越小，形态相似度排名越高。</p>
        </details>
      </section>`;
    const view=root.querySelector('.tw-view');
    const find = selector => view.querySelector(selector);
    const all = selector => Array.from(view.querySelectorAll(selector));
    const layerButtons = layers.map(([key,label]) => {
      const button = document.createElement('button');
      button.type='button';
      button.textContent=label;
      button.dataset.band=key;
      button.onclick=()=>{layer=key; updateImages();};
      find('.tw-layers').append(button);
      return button;
    });

    function updateImages() {
      layerButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.band===layer)));
      const label = layers.find(row => row[0]===layer)[1];
      all('.tw-side img').forEach((img,i) => {
        const c=i ? b : a;
        img.alt=c.name+' · '+label;
        img.src=c.tiles[layer];
      });
    }

    function clearCharts() {
      cleanups.forEach(dispose=>dispose());
      cleanups=[];
    }

    const selectors = all('.tw-side select');
    selectors.forEach((select,i) => {
      data.cities.forEach(c => select.add(new Option(c.name,c.id)));
      select.onchange = () => {
        if (i===0) {
          a=byId.get(select.value);
          b=byId.get(a.twins[0].id);
        } else {
          b=byId.get(select.value);
        }
        update();
      };
    });
    const bestButtons = a.twins.map((_,i) => {
      const button=document.createElement('button');
      button.type='button';
      button.innerHTML='<b></b><span></span><small></small>';
      button.firstElementChild.textContent=String(i+1).padStart(2,'0');
      button.onclick=()=>{b=byId.get(a.twins[i].id); update();};
      find('.tw-best').append(button);
      return button;
    });
    find('.tw-swap').onclick=()=>{[a,b]=[b,a];update();};
    find('.tw-explain span').textContent=data.pairs.length;

    function update() {
      clearCharts();
      const both=[a,b];
      const result=compare(data,a,b);
      const scale=roseScale([...a.rose,...b.rose]);
      const rank=a.twins.findIndex(c=>c.id===b.id);
      find('.tw-marker').textContent=a.city===b.city ? '同城对照' : rank<0 ? '异地对照' : '异地近邻 · 第 '+(rank+1)+' 名';
      find('.tw-score strong').textContent=fmt(result.score)+'%';
      all('.tw-score dd').forEach((dd,i)=>{
        dd.textContent=[fmt(result.km)+' km',fmt(result.distance,3),fmt(result.euclidean,3)][i];
      });
      find('.tw-scale').textContent='正北向上 · 外圈 '+scale+'%';
      find('.tw-note').textContent='百分位最接近的指标为'+result.closest.label+'，相差 '+fmt(result.closest.gap)+
        '。差距最大的是'+result.farthest.label+'，相差 '+fmt(result.farthest.gap)+'。';
      for (const option of selectors[1].options) option.disabled=option.value===a.id;
      updateImages();
      both.forEach((c,i) => {
        const side=all('.tw-side')[i], plot=all('.tw-roses > div')[i];
        selectors[i].value=c.id;
        const date=side.querySelector('time');
        date.textContent='S2 · '+c.s2_date;
        date.dateTime=c.s2_date;
        const map=side.querySelector('.tw-map');
        map.hidden=!onMap;
        map.onclick=()=>onMap?.(c.id);
        all('.tw-legend span')[i].textContent=(i?'B　':'A　')+c.name;
        plot.querySelector('span').textContent=(i?'B　':'A　')+c.city;
        const peak=c.rose.indexOf(Math.max(...c.rose))*10;
        plot.querySelector('small').textContent='主轴 '+peak+'° / '+(peak+180)+'° · Φ '+fmt(c.raw_dna.grid_order,3);
        cleanups.push(rose(plot.querySelector('.tw-rose'), c.rose, i ? gold : mint, scale));
      });
      cleanups.push(render(find('.tw-radar'),radarOption(data.features,both)));
      bestButtons.forEach((button,i)=>{
        const twin=a.twins[i];
        button.setAttribute('aria-pressed', String(twin.id===b.id));
        button.querySelector('span').textContent=twin.name;
        button.querySelector('small').textContent=fmt(twin.similarity_pct)+'%';
      });
      const table=find('tbody');
      table.replaceChildren();
      data.features.forEach(f=>{
        const row=table.insertRow();
        const vals=both.flatMap(c=>[fmt(c.raw_dna[f.key],3),fmt(c.pct_dna[f.key])]);
        [f.label,f.unit,...vals].forEach(v=>{row.insertCell().textContent=v;});
      });
    }

    update();
    return () => {clearCharts();view.remove();};
  }

  window.CityCharts={mount,rose};
})();
