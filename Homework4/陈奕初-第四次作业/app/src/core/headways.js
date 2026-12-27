// Shanghai_metro_data/地铁运营时间/hcskb_raw.html，按合并单元格展开。
// 起点、区段分界站、工作日、周末。每行首项为其余时段，之后为 [起分,止分,班距秒,反向班距秒?]。
// 范围取中点。支线首段以线路端点区分。9 号线早晚高峰分界不同，保留两个分界。
const schedules = {
  1: ['莘庄', [], [390, [420,540,150], [540,1020,300], [1020,1140,180]], [540,[540,1200,240]]],
  2: ['国家会展中心', ['淞虹路','广兰路'], [450,[450,600,[225,150,225]],[600,1020,300],[1020,1230,[270,180,270]]], [450,[510,1230,240]]],
  3: ['上海南站', ['长江南路'], [540,[450,570,400,240],[570,1020,480],[1020,1170,300]], [[510,630],[480,1200,[390,780]]]],
  4: ['内圈', [], [660,[450,540,240,400],[540,1020,480],[1020,1170,300]], [660,[480,1200,390]]],
  5: ['莘庄', ['东川路'], [585,[420,570,[150,225]],[570,1020,[360,720]],[1020,1200,[180,270]]], [585,[420,1200,[270,540]]]],
  6: ['港城路', ['巨峰路','高青路'], [[660,330,660],[440,540,[120,120,240]],[540,990,390],[990,1140,[225,150,225]]], [[660,450,660],[510,1230,[480,240,480]]]],
  7: ['美兰湖', ['祁华路','杨高南路'], [[630,390,390],[450,540,[210,120,240],[210,150,300]],[540,1050,420],[1050,1140,[600,300,300],[210,150,330]]], [[630,390,390],[480,1200,[540,360,360]]]],
  8: ['市光路', ['延吉中路','东方体育中心'], [[660,330,660],[435,560,[210,135,150],[210,120,135]],[560,1020,[520,260,520]],[1020,1160,[330,165,165]]], [[660,330,660],[480,1140,[330,220,330]]]],
  9: ['上海松江站', ['佘山','杨高中路','金吉路'], [540,[450,540,[165,110,110,330],[300,150,150,300]],[540,1020,360],[1020,1170,[360,180,360,360],[245,135,300,300]]], [480,[480,1200,300]]],
  10: ['虹桥火车站', ['龙溪路','江湾体育场','新江湾城'], [[600,390,540,540],[450,540,[240,150,292.5,292.5]],[540,1050,[360,240,360,360]],[1050,1200,[270,180,270,270]]], [[600,390,390,540],[420,1350,[360,225,300,600]]]],
  11: ['嘉定北', ['嘉定新城','南翔','三林','罗山路'], [[660,360,360,360,360],[450,540,[450,165,120,180,360],[525,225,150,225,450]],[540,1080,[720,360,360,360,360]],[1080,1140,[420,210,210,210,420],[360,150,150,150,360]]], [[660,420,420,420,420],[480,1200,[600,300,300,300,300]]]],
  12: ['七莘路', ['虹梅路','巨峰路'], [450,[450,570,[330,165,330]],[570,990,420],[990,1200,[450,225,450]]], [570,[480,1140,360]]],
  13: ['金运路', ['华鹏路'], [480,[450,570,[165,330]],[570,1020,420],[1020,1170,[180,360]]], [480,[510,1230,360]]],
  14: ['封浜', ['真新新村','蓝天路'], [510,[420,570,[360,180,400],[400,200,400]],[570,1000,510],[1000,1200,[480,240,480]]], [510,[420,1260,420]]],
  15: ['紫竹高新区', ['双柏路','古浪路'], [510,[440,560,[405,200,310],[450,225,225]],[560,990,480],[990,1200,[540,270,360]]], [570,[420,1220,450]]],
  16: ['龙阳路', [], [600,[450,630,210],[630,990,450],[990,1290,240]], [510,[420,1230,360]]],
  17: ['西岑', ['淀山湖大道'], [570,[420,570,[360,180]],[570,1020,600],[1020,1200,[480,240]]], [630,[450,1260,420]]],
  18: ['航头', ['沈梅路','长江南路'], [600,[450,540,[360,165,240],[360,180,240]],[540,1020,480],[1020,1150,[420,210,280]]], [690,[420,1260,390]]],
  PJ: ['沈杜公路', [], [600,[420,540,255],[1080,1200,300]], [600]],
};
const extended = {1:[1350,750],2:[1380,900],7:[1350,1080],8:[1350,750],9:[1375,1020],10:[1350,870],13:[1350,1050]};

// Fixed departures in the same operating tables. Only the listed airport stops allow boarding.
export function fixedSchedule(graph, pattern) {
  const { line, nodes } = pattern;
  if (line === '2-night' || line === '10-night') {
    const times = line === '2-night'
      ? { '虹桥火车站': [1384,1410], '虹桥2号航站楼': [1386,1412] }
      : { '虹桥火车站': [1365,1380], '虹桥2号航站楼': [1366,1381], '虹桥1号航楼': [1369,1384] };
    return (i, j, dow, ready) => {
      if (line === '10-night' && (dow === 5 || dow === 6)) return;
      const time = times[graph.nodes.get(nodes[i]).st]?.find(t => t >= ready);
      if (time != null) return { time };
    };
  }
  if (line !== '16-exp') return;
  const outbound = graph.nodes.get(nodes[0]).st === '龙阳路';
  const times = outbound ? [0,6,18,26,43,46] : [0,3,21,29,41,46];
  const direct = outbound ? [450,465,750] : [750,1040,1080];
  return (i, j, dow, ready, nonstop) => {
    const work = dow !== 0 && dow !== 6;
    if (nonstop) {
      if (!work || i !== 0 || j !== nodes.length - 1) return;
      const time = direct.find(t => t >= ready);
      if (time != null) return { time, travel: 34 };
      return;
    }
    for (let hour = 7; hour <= 21; hour++) {
      if (work && (hour === 8 || hour === 9 || (!outbound && hour === 18))) continue;
      const offsets = work && !outbound && hour === 7 ? [0,3,21,30,42,48] : times;
      const time = hour * 60 + offsets[i];
      if (time >= ready) return { time, travel: offsets[j] - offsets[i] };
    }
  };
}

export function sectionSchedule(graph, pattern) {
  const { line, nodes, circle } = pattern;
  if (!schedules[line]) return;
  const [origin, boundaries, work, weekend] = schedules[line];
  const names = nodes.map(id => graph.nodes.get(id).st);
  const ends = [names[0], names.at(-1)];
  const forward = circle ? circle === origin : [origin, '航中路', '花桥'].includes(names[0]);
  const minhang = ends.includes('闵行开发区');
  const hangzhong = ends.includes('航中路');
  const ordered = forward ? names : names.toReversed();
  const cuts = boundaries.map(name => ordered.indexOf(name));
  if (cuts.includes(-1)) return;
  const zones = nodes.slice(1).map((_, i) => cuts.filter(c => c <= (forward ? i : nodes.length - 2 - i)).length);
  return { zones, interval(i, j, dow, clock) {
    const minute = ((clock % 1440) + 1440) % 1440;
    const late = extended[line];
    if ((dow === 5 || dow === 6) && late && (minute >= late[0] || minute < 180)) return late[1];
    if (line === '1' && dow === 5 && minute >= 900 && minute < 1020) return 180;
    const [other, ...slots] = dow === 0 || dow === 6 ? weekend : work;
    const slot = slots.find(([a,b]) => a <= minute && minute < b);
    const values = slot ? (forward ? slot[2] : slot[3] ?? slot[2]) : other;
    if (typeof values === 'number') return values;
    // Through trains must serve every traversed section. Shared sections already include both branches.
    const a = Math.min(zones[i], zones[j-1]), b = Math.max(zones[i], zones[j-1]);
    let h = 0;
    for (let k = a; k <= b; k++) {
      let sec = values[k];
      if (k === 1 && minhang && dow >= 1 && dow <= 5 && slot) sec = ({420:450,1020:540})[slot[0]] ?? sec;
      if (k === 0 && hangzhong && slot) sec = ({450:472.5,540:720,1050:540,420:600})[slot[0]] ?? sec;
      h = Math.max(h, sec);
    }
    return h;
  }};
}
