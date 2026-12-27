const byGateCode = (name) => String(name || '').normalize('NFKC').replace(/\s+/g, '').toUpperCase()
  .replace(/(?:号)?(?:出入口|出口|入口|口)(?:\([^)]*\))?$/, '');

const staffCost = (lift) => lift?.staff ? 2 : 0;

export class StationFacilities {
  constructor(data) {
    this.asOf = data?.asOf;
    this.stations = data?.stations;
  }

  line(node) {
    return this.stations?.[node.st]?.lines[node.line.split('-')[0]];
  }

  liftAt(line, code) {
    return line?.lifts.find((lift) => lift.ground && !lift.staff && lift.gates.includes(code))
      || line?.lifts.find((lift) => lift.ground && lift.gates.includes(code));
  }

  toiletAt(line, code) {
    const nearby = line?.toilets.filter((toilet) => toilet.gates.includes(code)) || [];
    return nearby.find((toilet) => toilet.accessible) || nearby[0];
  }

  gateTargets(station, reverse, original) {
    const byCode = this.stations?.[station.station]?.gates || {};
    const role = reverse ? 'exit' : 'entry';
    const allowed = (name) => !/关闭|封闭|停用|暂停/.test(name)
      && !(reverse ? /仅进|只进|^入口$/ : /仅出|只出|^出口$/).test(name);
    const coordinates = ({ lon, lat }) => `${lon},${lat}`;
    const blocked = new Set(original.filter((gate) => !gate[role] || !allowed(gate.name)).map(coordinates));
    const candidates = Object.entries(byCode).flatMap(([code, record]) => record.open !== false && allowed(record.name)
      ? record.locations.filter((location) => location[role] && !blocked.has(coordinates(location)))
        .map((location) => ({ ...location, name: record.name, code })) : []);
    for (const gate of original) {
      const code = byGateCode(gate.name);
      const record = byCode[code];
      if (!blocked.has(coordinates(gate))
          && record?.open !== false && !record?.locations.length) candidates.push({ ...gate, code });
    }
    return candidates;
  }

  use(node, action, gate, toNode) {
    const line = this.line(node);
    const other = toNode && this.line(toNode);
    const platformLifts = [line, ...(toNode ? [other] : [])].map((record) => record?.lifts.filter((lift) => lift.platform) || []);
    const platform = platformLifts.every((lifts) => lifts.length > 0);
    const platformStaff = platform && platformLifts.some((lifts) => lifts.every((lift) => lift.staff));
    const toilets = [...(line?.toilets || []), ...(other?.toilets || [])];
    if (action === 'transfer') toilets.sort((a, b) => (a.zone !== '费区内') - (b.zone !== '费区内'));
    let gateCode = gate?.code;
    let recommendedGate = false;
    const gates = this.stations?.[node.st]?.gates || {};
    if (!gate && action !== 'transfer') {
      const recommended = Object.entries(gates).filter(([code, record]) => record.open && this.liftAt(line, code))
        .sort(([a], [b]) => staffCost(this.liftAt(line, a)) - staffCost(this.liftAt(line, b))
          || Number(Boolean(this.toiletAt(line, b))) - Number(Boolean(this.toiletAt(line, a)) ))[0];
      gateCode = recommended?.[0];
      recommendedGate = Boolean(gateCode);
    }
    const gateLift = gateCode && gates[gateCode]?.open ? this.liftAt(line, gateCode) : undefined;
    const nearToilet = gateCode ? this.toiletAt(line, gateCode) : undefined;
    const toilet = nearToilet?.accessible ? nearToilet : toilets.find((entry) => entry.accessible) || nearToilet || toilets[0];
    const penalizeGate = action !== 'transfer';
    const penalty = (platform ? 0 : 7) + (toilet?.accessible ? 0 : toilet ? 2 : 6)
      + (penalizeGate ? (gateLift ? staffCost(gateLift) : 13) + (nearToilet ? 0 : 1) : 0);
    return { action, station: node.st, platform, platformStaff, toilet, nearToilet, gateLift,
      penalty: penalty + (platformStaff ? 2 : 0), recommendedGate,
      gate: gate?.name || gates[gateCode]?.name, line: node.line, toLine: toNode?.line };
  }
}

export function addFacility(label, fact) {
  if (!fact) return label;
  return { ...label, facilityPenalty: label.facilityPenalty + fact.penalty,
    facilityUses: [...label.facilityUses, fact] };
}

export function facilityReason(plan) {
  const use = plan.accessibility?.uses;
  if (!use?.length) return '';
  const gates = use.filter((item) => item.gateLift)
    .map(({ station, gate }) => `${station}${gate}`);
  const toilets = [...new Set(use.filter((item) => item.toilet?.accessible).map((item) => item.station))];
  const general = [...new Set(use.filter((item) => item.toilet && !item.toilet.accessible).map((item) => item.station))];
  const notes = [...new Set(gates)];
  const lift = notes.length ? `${notes.length > 2 ? notes.slice(0, 2).join('、') + '等站口' : notes.join('、')}附近有电梯`
    : use.some((item) => item.platform) ? '部分车站有站台电梯' : '电梯待确认';
  const restroom = toilets.length ? `${toilets[0]}${toilets.length > 1 ? '等站' : ''}有无障碍厕所`
    : general.length ? `${general[0]}${general.length > 1 ? '等站' : ''}有厕所` : '厕所待确认';
  return `${lift}，${restroom}。`;
}

export function facilityDetail(fact) {
  const notes = [];
  if (fact.gateLift) notes.push(`${fact.recommendedGate ? '建议' : ''}${fact.gate}附近电梯 ${fact.gateLift.name}`);
  else if (fact.action !== 'transfer') notes.push(`${fact.gate || '出入口'}附近电梯待确认`);
  if (fact.platform) notes.push(fact.action === 'transfer' ? '涉及线路记录有站台电梯，换乘通道需现场确认' : '该线路记录有站台电梯');
  else notes.push('站台电梯信息待确认');
  if (fact.platformStaff) notes.push('所涉站台电梯有非自助记录，请联系车站工作人员');
  if (fact.toilet) notes.push(`${fact.toilet.accessible ? '无障碍厕所' : '厕所'} ${fact.toilet.name}`);
  else notes.push('厕所位置待确认');
  return notes;
}

export function facilityDate(plan) {
  return plan.accessibility?.asOf ? `设施记录日期 ${plan.accessibility.asOf}` : '';
}
