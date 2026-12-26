const labels = {
  toe_mark: '鞋头标记点', heel_mark: '后跟标记点',
  inner_mark: '内侧标记点', outer_mark: '外侧标记点',
  detail_a: '特征点 A', detail_b: '特征点 B', detail_c: '特征点 C', detail_d: '特征点 D',
};

export function showLandmarks(job) {
  const panel = document.getElementById('landmarkPanel');
  panel.hidden = false;
  panel.replaceChildren();
  let observations = [], image = new Image(), currentView = 1, edited = false, saving = false;
  const details = document.createElement('details');
  const summary = document.createElement('summary'); summary.textContent = '可选：标注对应点与已知距离';
  const help = document.createElement('p');
  help.textContent = '在至少两张照片中标注同一个缝线交点或图案角点。不要把随视角变化的轮廓最外侧当作固定点。此功能检查对应关系并估计尺度，尚未参与模型形状优化。';
  const controls = document.createElement('div'); controls.className = 'landmark-controls';
  const view = document.createElement('select'); view.setAttribute('aria-label', '标注照片');
  const validViews = job.report.camera_valid_views;
  for (let i = 1; i <= job.report.input_count; i++) {
    const option = new Option(`照片 ${i}`, String(i));
    option.disabled = !!validViews && !validViews.includes(i); view.add(option);
  }
  if (validViews?.length) view.value = String(validViews[0]);
  const label = document.createElement('select'); label.setAttribute('aria-label', '特征点名称');
  Object.entries(labels).forEach(([key, title]) => label.add(new Option(title, key)));
  const canvas = document.createElement('canvas'); canvas.width = canvas.height = 512;
  canvas.className = 'landmark-canvas'; canvas.setAttribute('aria-label', '点击处理图标注特征点');
  const list = document.createElement('div'); list.className = 'landmark-list';
  const status = document.createElement('p'); status.setAttribute('role', 'status');
  const ctx = canvas.getContext('2d');
  function paint() {
    ctx.clearRect(0, 0, 512, 512);
    if (image.complete && image.naturalWidth) ctx.drawImage(image, 0, 0, 512, 512);
    observations.filter(p => p.view === currentView).forEach(p => {
      ctx.beginPath(); ctx.arc(...p.xy, 6, 0, 2 * Math.PI); ctx.fillStyle = '#e76739'; ctx.fill();
      ctx.strokeStyle = 'white'; ctx.lineWidth = 2; ctx.stroke();
      ctx.font = '14px sans-serif'; ctx.fillStyle = '#282d28'; ctx.fillText(labels[p.label], Math.min(p.xy[0] + 9, 365), Math.max(18, p.xy[1] - 9));
    });
    list.replaceChildren();
    observations.forEach((p, index) => {
      const button = document.createElement('button'); button.type = 'button';
      button.textContent = `照片 ${p.view} · ${labels[p.label]} ×`;
      button.title = '删除这个标注';
      button.onclick = () => { if (!saving) { observations.splice(index, 1); invalidate(); paint(); } };
      list.append(button);
    });
  }
  function load() {
    currentView = Number(view.value); image = new Image();
    image.onload = paint; image.onerror = () => { status.textContent = '这张处理图暂时无法读取。'; };
    image.src = `/api/jobs/${job.id}/views/${currentView}`;
  }
  view.onchange = load;
  canvas.onclick = event => {
    if (saving || !image.complete || !image.naturalWidth) return;
    const bounds = canvas.getBoundingClientRect();
    const style = getComputedStyle(canvas), left = parseFloat(style.borderLeftWidth) || 0, top = parseFloat(style.borderTopWidth) || 0;
    const width = bounds.width - left - (parseFloat(style.borderRightWidth) || 0);
    const height = bounds.height - top - (parseFloat(style.borderBottomWidth) || 0);
    const xy = [Math.max(0, Math.min(511, (event.clientX - bounds.left - left) / width * 512)),
                Math.max(0, Math.min(511, (event.clientY - bounds.top - top) / height * 512))];
    const existing = observations.find(p => p.view === currentView && p.label === label.value);
    if (existing) existing.xy = xy;
    else observations.push({view: currentView, label: label.value, xy});
    invalidate(); paint();
  };
  const distanceRow = document.createElement('div'); distanceRow.className = 'landmark-controls';
  const a = document.createElement('select'), b = document.createElement('select');
  a.setAttribute('aria-label', '已知距离起点'); b.setAttribute('aria-label', '已知距离终点');
  Object.entries(labels).forEach(([key, title]) => { a.add(new Option(title, key)); b.add(new Option(title, key)); });
  b.value = 'heel_mark';
  const metres = document.createElement('input'); metres.type = 'number'; metres.min = '0.05'; metres.max = '20'; metres.step = '0.001';
  metres.placeholder = '可选：实测距离（米）'; metres.setAttribute('aria-label', '两点实际距离，米');
  const save = document.createElement('button'); save.type = 'button'; save.className = 'button secondary small'; save.textContent = '保存并分析对应点';
  const download = document.createElement('a'); download.className = 'text-link'; download.textContent = '下载几何辅助记录'; download.hidden = true;
  function invalidate() { edited = true; download.hidden = true; status.textContent = ''; }
  for (const field of [a, b, metres]) field.oninput = invalidate;
  save.onclick = async () => {
    if (!observations.length) { status.textContent = '请先在照片中标注特征点。'; return; }
    const payload = { observations };
    if (metres.value) payload.known_distance = {a: a.value, b: b.value, metres: Number(metres.value)};
    save.disabled = true; saving = true;
    try {
      const response = await fetch(`/api/jobs/${job.id}/landmarks`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      const report = await response.json();
      if (!response.ok) throw new Error(report.detail || '分析未能完成。');
      const usable = report.landmarks.filter(point => point.usable);
      status.textContent = `已保存 ${observations.length} 个标注，${usable.length} 个物理点可三角化。`;
      if (report.scaling) status.textContent += ` 每模型单位约 ${report.scaling.metres_per_model_unit.toFixed(4)} 米；尚未应用到模型，不代表测量精度。`;
      else status.textContent += ' 暂未确定真实尺度。';
      if (report.warnings.length) status.textContent += ' ' + report.warnings.join(' ');
      for (const point of report.landmarks) {
        const line = document.createElement('span'); line.style.display = 'block';
        line.textContent = `${labels[point.label]}：` + (point.usable
          ? `重投影偏差中位数 ${point.median_reprojection_pixels.toFixed(2)} 像素，仅表示对应一致性。`
          : point.reason);
        status.append(line);
      }
      download.href = `/api/jobs/${job.id}/files/geometry.json`; download.hidden = false;
    } catch (error) { status.textContent = error.message; }
    finally { save.disabled = false; saving = false; }
  };
  controls.append(view, label); distanceRow.append(a, b, metres);
  details.append(summary, help, controls, canvas, list, distanceRow, save, status, download);
  panel.append(details);
  fetch(`/api/jobs/${job.id}/files/geometry.json`).then(r => r.ok ? r.json() : null).then(report => {
    if (!report || edited) return;
    observations = report.observations.filter(point => Object.hasOwn(labels, point.label));
    if (report.scaling && Object.hasOwn(labels, report.scaling.a) && Object.hasOwn(labels, report.scaling.b)) { a.value = report.scaling.a; b.value = report.scaling.b; metres.value = report.scaling.known_metres; }
    paint();
  }).catch(() => {});
  load();
}
