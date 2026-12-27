// 出行模式与偏好 -> 代价权重
// 所有权重都以「分钟」为统一量纲，便于解释与调参

export const ACCESSIBILITY_INTENT = /无障碍|轮椅|婴儿车|电梯|老人|爸妈|长辈|带娃|带孩子|带小孩|婴儿/;

export const MODES = [
  {
    id: 'fast', name: '最速模式',
    desc: '优先缩短到达时间。',
    sliders: { metroFirst: 0, fewerTransfer: 0, waitTolerance: 100, transferWalkTolerance: 100, commuteBuffer: 0 },
  },
  {
    id: 'commute', name: '通勤模式',
    desc: '综合比较用时、估算票价、步行、候车和换乘。',
    sliders: { metroFirst: 45, fewerTransfer: 65, waitTolerance: 35, transferWalkTolerance: 45, commuteBuffer: 80 },
  },
  {
    id: 'tour', name: '旅游模式',
    desc: '按额外时间预算探索沿途景点。',
    sliders: { metroFirst: 40, fewerTransfer: 35, waitTolerance: 75, transferWalkTolerance: 65, commuteBuffer: 15 },
  },
  {
    id: 'care', name: '无障碍模式',
    desc: '优先选择有电梯、厕所的车站和有地面电梯的出入口，并兼顾步行与换乘。',
    sliders: { metroFirst: 70, fewerTransfer: 90, waitTolerance: 30, transferWalkTolerance: 15, commuteBuffer: 60 },
  },
];

export const SLIDER_DEFS = [
  { key: 'metroFirst', name: '少步行', lo: '可多步行', hi: '少步行',
    tip: '调整步行距离在路线比较中的权重' },
  { key: 'fewerTransfer', name: '少换乘', lo: '可多换乘', hi: '尽量少换乘',
    tip: '每次换乘折算成多少分钟，越高越排斥换乘' },
  { key: 'waitTolerance', name: '等候容忍度', lo: '尽量少等', hi: '可多等候',
    tip: '你能忍多久的等车。越低越会为了少等而换条线路' },
  { key: 'transferWalkTolerance', name: '换乘距离容忍度', lo: '尽量少走', hi: '可多步行',
    tip: '换乘通道的步行距离。越低越会绕开大站换乘' },
  { key: 'commuteBuffer', name: '通勤时间冗余度', lo: '少留余量', hi: '多留余量',
    tip: '愿意为「准点」额外付出多少时间，越高越偏向波动小的方案' },
];

// Convert meter-based instructions and legacy inputs to the same 0–100 sliders.
export function walkingSliders({ maxWalkM, maxTransferM, lessWalking, walkPreference }) {
  const result = {};
  if (Number.isFinite(maxWalkM)) result.metroFirst = Math.round(100 / (1 + (Math.max(0, maxWalkM) / 1500) ** 1.5));
  if (lessWalking) result.metroFirst = Math.max(85, result.metroFirst ?? 0);
  if (Number.isFinite(walkPreference)) result.metroFirst = walkPreference;
  if (Number.isFinite(maxTransferM)) result.transferWalkTolerance = Math.round(100 * Math.max(0, maxTransferM) / (300 + Math.max(0, maxTransferM)));
  return result;
}

export function walkingCost(walkM, transferM, w) {
  return (walkM - transferM + transferM * (.5 + w.transferWalk)) / 100 * w.walk
    + transferM / 100 * (w.transferOnly || 0);
}

/** 由模式 + 滑杆得到代价权重（单位：分钟） */
export function computeWeights(modeId, sliders) {
  const s = sliders;
  const w = {
    time: 1,                                                     // 每分钟在车上/路上 = 1
    transfer: 0.6 + (s.fewerTransfer / 100) * 7,                  // 每次换乘折算分钟
    walk: 0.12 + (s.metroFirst / 100) * 0.55,                     // 每 100m 步行折算分钟
    wait: 1.7 - (s.waitTolerance / 100) * 1.3,                     // 每等待 1 分钟折算分钟
    transferWalk: 1.15 - (s.transferWalkTolerance / 100) * 1.0,     // 换乘走行距离额外系数
    risk: (s.commuteBuffer / 100) * 2.6,                           // 每 1 分钟迟到缓冲折算分钟
    exit: 1.5,                                                     // 出站换乘额外惩罚
    poi: 0,
  };
  if (modeId === 'fast') {
    w.transfer = s.fewerTransfer * 0.07;
    w.walk = s.metroFirst * 0.006;
    w.wait = (100 - s.waitTolerance) * 0.017;
    w.transferWalk = 0.5;
    w.transferOnly = (100 - s.transferWalkTolerance) * 0.009;
    w.exit = 0;
  }
  if (modeId === 'care') { w.exit = 6; w.transfer *= 1.25; w.walk *= 1.2; }
  if (modeId === 'tour') { w.poi = 1; w.time = 0.8; }
  if (modeId === 'commute') {
    w.fare = 2.5;
    w.risk *= 1.2;
    w.wait *= 1.15;
  }
  // Strong preferences justify extra travel time, but every route remains eligible.
  w.walk += 3 * (Math.max(0, s.metroFirst - 50) / 50) ** 2;
  w.transferOnly = (w.transferOnly || 0) + 2 * (Math.max(0, 50 - s.transferWalkTolerance) / 50) ** 2;
  return w;
}

export function modeById(id) {
  return MODES.find((m) => m.id === id) || MODES[0];
}

/** 追加一个目的地后，各滑杆的推荐值（用于「顺路玩」） */
export function blendForPoi(sliders) {
  return { ...sliders, waitTolerance: Math.max(sliders.waitTolerance, 60) };
}
