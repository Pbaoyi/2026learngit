import { fmtDist, haversine } from './core/geo.js';

const LONGITUDE_SCALE = Math.cos(31.2 * Math.PI / 180);
const CITY = [121.474, 31.235];
const OVERVIEW = [[121.295, 31.115], [121.655, 31.355]];
const AREAS = [
  ['长宁区', 121.370, 31.224], ['静安区', 121.447, 31.250],
  ['黄浦区', 121.489, 31.213], ['徐汇区', 121.430, 31.174],
  ['虹口区', 121.485, 31.281], ['杨浦区', 121.539, 31.284],
  ['浦东新区', 121.564, 31.206], ['黄浦江', 121.484, 31.180],
  ['闵行区', 121.376, 31.114], ['普陀区', 121.384, 31.274],
  ['宝山区', 121.437, 31.390], ['嘉定区', 121.247, 31.395],
  ['松江区', 121.213, 31.042], ['青浦区', 121.130, 31.163],
  ['奉贤区', 121.475, 30.930], ['临港新片区', 121.906, 30.900],
];
const ROUTE_COLORS = { '2': '#529219', '3': '#a78004', '9': '#187ea6', '10': '#8550aa',
  '13': '#b85091', '15': '#8b724f', '16': '#168975', '16-exp': '#168975', '18': '#937805' };
const colorOf = (leg) => ROUTE_COLORS[leg.line] || leg.color || '#22694e';

function bounds(paths) {
  const box = [Infinity, Infinity, -Infinity, -Infinity];
  for (const path of paths) for (const [x, y] of path) {
    box[0] = Math.min(box[0], x);
    box[1] = Math.min(box[1], y);
    box[2] = Math.max(box[2], x);
    box[3] = Math.max(box[3], y);
  }
  return box;
}

export class RouteMap {
  constructor(canvas, scaleLabel, onPick) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.center = CITY.slice();
    this.scale = 2400;
    this.scaleLabel = scaleLabel;
    this.onPick = onPick;
    this.stations = [];
    this.network = [];
    this.pins = [];
    this.base = {};
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas);
    this.bind();
  }

  resize() {
    this.width = this.canvas.clientWidth;
    this.height = this.canvas.clientHeight;
    const ratio = Math.min(devicePixelRatio || 1, 2);
    this.canvas.width = Math.round(this.width * ratio);
    this.canvas.height = Math.round(this.height * ratio);
    this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    if (!this.fitted) this.fit();
    else this.invalidate();
  }

  setNetwork(network, stations) {
    this.stations = stations;
    this.network = network.features.flatMap(({ geometry, properties }) =>
      geometry.coordinates.map((path) => ({ path, color: properties.color, box: bounds([path]) })));
    this.invalidate();
  }

  setBasemap(base) {
    for (const [key, list] of Object.entries(base)) {
      const polygon = key === 'water' || key === 'park';
      this.base[key] = list.map((item) => {
        const paths = polygon ? item : [item];
        return { paths, box: bounds(paths) };
      });
    }
    this.invalidate();
  }

  setRoute(plan, places, fit = true) {
    this.plan = plan;
    this.pins = places;
    if (fit) this.fit();
    else this.invalidate();
  }

  pixel(lon, lat) {
    return [(lon - this.center[0]) * LONGITUDE_SCALE * this.scale + this.width / 2,
      (this.center[1] - lat) * this.scale + this.height / 2];
  }

  geo(x, y) {
    return [this.center[0] + (x - this.width / 2) / (this.scale * LONGITUDE_SCALE),
      this.center[1] - (y - this.height / 2) / this.scale];
  }

  fit() {
    if (!this.width || !this.height) return;
    const coords = [...(this.plan?.geom || []), ...this.pins.map((p) => [p.lon, p.lat])];
    const [a, b, c, d] = bounds([coords.length ? coords : OVERVIEW]);
    this.center = [(a + c) / 2, (b + d) / 2];
    const padding = this.width < 460 ? 118 : 177;
    this.scale = Math.max(260, Math.min(12000,
      (this.width - padding) / Math.max(0.006, (c - a) * LONGITUDE_SCALE),
      (this.height - 105) / Math.max(0.006, d - b)));
    this.fitted = true;
    this.invalidate();
  }

  zoom(factor, x = this.width / 2, y = this.height / 2) {
    const before = this.geo(x, y);
    this.scale = Math.max(330, Math.min(88000, this.scale * factor));
    const after = this.geo(x, y);
    this.center[0] += before[0] - after[0];
    this.center[1] += before[1] - after[1];
    this.invalidate();
  }

  pan(dx, dy) {
    this.center[0] -= dx / (this.scale * LONGITUDE_SCALE);
    this.center[1] += dy / this.scale;
    this.invalidate();
  }

  invalidate() {
    if (this.pendingFrame) return;
    this.pendingFrame = requestAnimationFrame(() => {
      this.pendingFrame = 0;
      this.draw();
    });
  }

  trace(path, close = false) {
    if (!path.length) return;
    const ctx = this.ctx;
    ctx.moveTo(...this.pixel(...path[0]));
    for (let i = 1; i < path.length; i++) ctx.lineTo(...this.pixel(...path[i]));
    if (close) ctx.closePath();
  }

  basemap(kind, view, color, width = 0) {
    const ctx = this.ctx;
    ctx.beginPath();
    for (const { paths, box } of this.base[kind] || []) {
      if (box[0] > view[2] || box[2] < view[0] || box[1] > view[3] || box[3] < view[1]) continue;
      for (const path of paths) this.trace(path, !width);
    }
    if (width) {
      ctx.lineWidth = width;
      ctx.strokeStyle = color;
      ctx.stroke();
    } else {
      ctx.fillStyle = color;
      ctx.fill('evenodd');
    }
  }

  draw() {
    if (!this.width || !this.height) return;
    const ctx = this.ctx;
    const [left, top] = this.geo(-28, -28);
    const [right, bottom] = this.geo(this.width + 28, this.height + 28);
    const view = [left, bottom, right, top];
    ctx.fillStyle = '#ebeff3';
    ctx.fillRect(0, 0, this.width, this.height);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    this.basemap('park', view, '#e0e9df');
    if (this.scale > 1100) this.basemap('street', view, '#fff', this.scale > 5500 ? 1.2 : .65);
    this.basemap('road', view, '#fdfdff', this.scale > 3400 ? 2.3 : 1.05);
    this.basemap('water', view, '#cbdceb');
    this.basemap('river', view, '#c2d7e9', this.scale > 7000 ? 2.2 : 1.2);
    this.basemap('canal', view, '#ccdfee', .65);

    for (const { path, color, box } of this.network) {
      if (box[0] > right || box[2] < left || box[1] > top || box[3] < bottom) continue;
      ctx.globalAlpha = this.plan ? .23 : .50;
      ctx.strokeStyle = color;
      ctx.lineWidth = this.plan ? 1.3 : 2.0;
      ctx.beginPath();
      this.trace(path);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    for (const [name, lon, lat] of AREAS) {
      const [x, y] = this.pixel(lon, lat);
      if (x > 16 && x < this.width - 16 && y > 12 && y < this.height - 14) {
        ctx.fillStyle = '#52677e';
        ctx.font = '600 13px "Microsoft YaHei UI", system-ui';
        ctx.textAlign = 'center';
        ctx.fillText(name, x, y);
      }
    }
    if (this.scale > 1350) {
      ctx.beginPath();
      for (const p of this.stations) {
        const [x, y] = this.pixel(p.lon, p.lat);
        if (x < 0 || x > this.width || y < 0 || y > this.height) continue;
        ctx.moveTo(x + 1.6, y);
        ctx.arc(x, y, 1.6, 0, Math.PI * 2);
      }
      ctx.fillStyle = '#6e849e83';
      ctx.fill();
    }
    for (const leg of this.plan?.legs || []) {
      if (leg.geom.length < 2) continue;
      const ride = leg.type === 'ride';
      const bus = leg.type === 'bus';
      const bike = leg.type === 'bike';
      ctx.beginPath();
      this.trace(leg.geom);
      ctx.lineWidth = ride || bus ? 8 : 5;
      ctx.strokeStyle = '#fffffff0';
      ctx.stroke();
      ctx.setLineDash(ride ? [] : bus ? [12, 4] : bike ? [6, 3] : [4, 5]);
      ctx.strokeStyle = ride ? colorOf(leg) : bus ? '#1f63a7' : bike ? '#087b66' : '#344c63';
      ctx.lineWidth = ride || bus ? 4.8 : bike ? 3.5 : 2.5;
      ctx.stroke();
      if (leg.snapFallback) {
        ctx.beginPath();
        if (leg.estimatedStartM) this.trace(leg.geom.slice(0, 2));
        if (leg.estimatedEndM) this.trace(leg.geom.slice(-2));
        ctx.strokeStyle = '#c46514';
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }
    const reserved = [];
    for (const leg of this.plan?.legs || []) {
      if (leg.type !== 'transfer') continue;
      this.pin(leg.geom[0], leg.station, '#8057a1', '换', reserved, 7);
    }
    for (const [index, p] of this.pins.entries()) {
      const mark = p.pinMark ?? (!index ? '起' : index === this.pins.length - 1 ? '终' : String(index));
      const color = p.pinMark ? (mark === '会' ? '#a8513d' : '#18654d')
        : !index ? '#18654d' : index === this.pins.length - 1 ? '#a8513d' : '#977123';
      this.pin([p.lon, p.lat], p.name, color, mark, reserved, 9);
    }
    const distance = haversine(...this.geo(0, 0), ...this.geo(80, 0));
    const power = 10 ** Math.floor(Math.log10(distance));
    const rounded = (distance / power >= 5 ? 5 : distance / power >= 2 ? 2 : 1) * power;
    this.scaleLabel.style.width = Math.max(30, rounded / distance * 80) + 'px';
    this.scaleLabel.textContent = fmtDist(rounded);
  }

  pin(coord, name, color, mark, reserved, radius) {
    const [x, y] = this.pixel(...coord);
    if (x < -10 || x > this.width + 10 || y < -10 || y > this.height + 10) return;
    const ctx = this.ctx;
    ctx.beginPath();
    ctx.arc(x, y, radius, 0, 2 * Math.PI);
    ctx.fillStyle = color;
    ctx.strokeStyle = '#fff';
    ctx.lineWidth = 2.4;
    ctx.fill();
    ctx.stroke();
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = '600 9px "Microsoft YaHei UI", system-ui';
    ctx.fillStyle = '#fff';
    ctx.fillText(mark, x, y);
    if (!name) return;
    ctx.font = '600 12px "Microsoft YaHei UI", system-ui';
    const label = name.length > 15 ? name.slice(0, 14) + '…' : name;
    const width = ctx.measureText(label).width + 10;
    const xs = x + radius + 4 + width < this.width - 3 ? x + radius + 4 : x - radius - 4 - width;
    const candidates = [y - 11, y + 12, y - 33];
    const py = candidates.find((ys) => ys > 4 && ys < this.height - 23
      && reserved.every(([rx, ry, rw]) => xs + width < rx || rx + rw < xs || ys + 21 < ry || ry + 21 < ys));
    if (py === undefined || xs < 4) return;
    reserved.push([xs, py, width]);
    ctx.beginPath();
    ctx.roundRect(xs, py, width, 21, 5);
    ctx.fillStyle = '#fffffff0';
    ctx.fill();
    ctx.textAlign = 'left';
    ctx.fillStyle = '#213c30';
    ctx.fillText(label, xs + 5, py + 11);
  }

  bind() {
    const canvas = this.canvas;
    canvas.addEventListener('pointerdown', (event) => {
      if (event.button !== 0 || this.drag) return;
      this.drag = { id: event.pointerId, x: event.offsetX, y: event.offsetY, moved: false };
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', (event) => {
      if (!this.drag || this.drag.id !== event.pointerId) return;
      const dx = event.offsetX - this.drag.x;
      const dy = event.offsetY - this.drag.y;
      if (!this.drag.moved && Math.hypot(dx, dy) < 4) return;
      this.drag = { ...this.drag, moved: true, x: event.offsetX, y: event.offsetY };
      canvas.classList.add('dragging');
      this.pan(dx, dy);
    });
    const end = (event) => {
      if (!this.drag || this.drag.id !== event.pointerId) return;
      if (!this.drag.moved && event.type === 'pointerup') this.pick(event.offsetX, event.offsetY);
      this.drag = null;
      canvas.classList.remove('dragging');
    };
    canvas.addEventListener('pointerup', end);
    canvas.addEventListener('pointercancel', end);
    canvas.addEventListener('wheel', (event) => {
      event.preventDefault();
      this.zoom(event.deltaY < 0 ? 1.2 : 1 / 1.2, event.offsetX, event.offsetY);
    }, { passive: false });
    canvas.addEventListener('keydown', (event) => {
      const movement = { ArrowLeft: [55, 0], ArrowRight: [-55, 0], ArrowUp: [0, 55], ArrowDown: [0, -55] };
      if (movement[event.key]) this.pan(...movement[event.key]);
      else if (event.key === '+' || event.key === '=') this.zoom(1.25);
      else if (event.key === '-') this.zoom(.8);
      else if (event.key === 'Enter' && canvas.classList.contains('picking')) this.pick(this.width / 2, this.height / 2);
      else return;
      event.preventDefault();
    });
  }

  pick(x, y) {
    const [lon, lat] = this.geo(x, y);
    const nearest = this.stations.reduce((best, place) => {
      const [sx, sy] = this.pixel(place.lon, place.lat);
      const d = Math.hypot(x - sx, y - sy);
      return d < best.d ? { d, place } : best;
    }, { d: 11 });
    this.onPick(nearest.place || { name: `地图点 ${lon.toFixed(4)}, ${lat.toFixed(4)}`, lon, lat });
  }
}
