import {showLandmarks} from './landmarks.js';
const $ = (id) => document.getElementById(id);
let files = [], objectUrls = [], currentJob = null, viewer = null, polling = null, busy = false;
const emptyCoverageChart = $('coverageChart').innerHTML;

function error(message) { $('errorBox').textContent = message; $('errorBox').hidden = !message; }
function setBusy(value) {
  busy = value; document.body.classList.toggle('busy', value);
  $('reconstruct').disabled = value || files.length < 2;
  $('loadDemo').disabled = value; $('chooseFiles').disabled = value;
  if (value) $('deleteJob').hidden = true;
}
function paintFiles() {
  for (const url of objectUrls) URL.revokeObjectURL(url);
  objectUrls = []; $('photoGrid').replaceChildren(); $('fileCount').textContent = `${files.length} / 8`;
  files.forEach((file, index) => {
    const cell = document.createElement('div'); cell.className = 'photo';
    const image = document.createElement('img'); image.src = URL.createObjectURL(file); image.alt = `待重建照片 ${index + 1}`; objectUrls.push(image.src);
    const number = document.createElement('span'); number.className = 'photo-number'; number.textContent = index + 1;
    const remove = document.createElement('button'); remove.textContent = '×'; remove.setAttribute('aria-label', `移除第 ${index + 1} 张照片`);
    remove.onclick = () => { if (!busy) { files.splice(index, 1); paintFiles(); } };
    cell.append(image, number, remove); $('photoGrid').append(cell);
  });
  $('reconstruct').disabled = busy || files.length < 2;
}
function addFiles(incoming) {
  if (busy) return;
  const accepted = [...incoming].filter(file => ['image/jpeg', 'image/png', 'image/webp'].includes(file.type));
  if (accepted.length !== incoming.length) error('目前支持 JPG、PNG 和 WebP 照片。'); else error('');
  if (files.length + accepted.length > 8) { error('每次最多使用 8 张照片，请保留视角最有区别的照片。'); return; }
  if (accepted.some(file => file.size > 20 * 1024 * 1024)) { error('单张照片请控制在 20 MB 以内。'); return; }
  files.push(...accepted); paintFiles();
}
$('chooseFiles').onclick = () => $('fileInput').click();
$('fileInput').onchange = event => { addFiles(event.target.files); event.target.value = ''; };
for (const name of ['dragenter', 'dragover']) $('dropzone').addEventListener(name, event => { event.preventDefault(); $('dropzone').classList.add('dragover'); });
for (const name of ['dragleave', 'drop']) $('dropzone').addEventListener(name, event => { event.preventDefault(); $('dropzone').classList.remove('dragover'); });
$('dropzone').addEventListener('drop', event => addFiles(event.dataTransfer.files));

async function request(path, options = {}) {
  const response = await fetch(path, options);
  let body; try { body = await response.json(); } catch { throw new Error('服务返回了无法读取的响应。'); }
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : '服务暂时无法处理请求。');
  return body;
}

function displayProgress(job) {
  $('progressPanel').hidden = false; $('stageText').textContent = job.message || '等待重建';
  $('progressText').textContent = `${job.progress || 0}%`; $('progressBar').style.width = `${job.progress || 0}%`;
  $('progressDetail').textContent = job.status === 'queued' ? '单次处理一组照片，请稍候。' : '请保留当前页面，完成后会自动显示结果。';
}
async function followJob(job) {
  currentJob = job; localStorage.setItem('shoebox-last-job', job.id);
  displayProgress(job);
  if (job.status === 'complete') { await showResult(job); return; }
  if (['failed', 'interrupted'].includes(job.status)) { setBusy(false); error(job.message); return; }
  polling = setTimeout(async () => {
    try { await followJob(await request(`/api/jobs/${job.id}`)); }
    catch (exc) { setBusy(false); error(exc.message); }
  }, 1500);
}
$('reconstruct').onclick = async () => {
  if (busy || files.length < 2) return;
  clearTimeout(polling); error(''); setBusy(true);
  const body = new FormData(); files.forEach(file => body.append('files', file)); body.append('remove_background', $('removeBackground').checked); body.append('name', $('shoeName').value);
  try { await followJob(await request('/api/jobs', { method: 'POST', body })); }
  catch (exc) { setBusy(false); error(exc.message); }
};
$('loadDemo').onclick = async () => {
  clearTimeout(polling); error(''); files = []; paintFiles(); setBusy(true);
  try { await followJob(await request('/api/demo', { method: 'POST' })); }
  catch (exc) { setBusy(false); error(exc.message); }
};

function showCoverage(coverage) {
  if (!coverage) {
    $('coverageChart').innerHTML = emptyCoverageChart;
    $('nextAngle').innerHTML = '待估计<span>°</span>'; $('coverageScore').textContent = '—';
    $('coverageDescription').textContent = '通过位姿质量检查的相机不足，暂不提供补拍方位。';
    $('nextDetail').textContent = '先补充相邻且有重叠的视角，再检查相机估计。';
    return;
  }
  const point = (angle, radius = 77) => [125 + radius * Math.sin(angle * Math.PI / 180), 110 - radius * Math.cos(angle * Math.PI / 180)];
  const next = coverage.next_relative_azimuth_degrees;
  let svg = '<svg viewBox="0 0 250 220" role="img" aria-label="估计相机方位与补拍建议"><circle cx="125" cy="110" r="77" fill="none" stroke="#d8ddcc" stroke-dasharray="3 5"/><circle cx="125" cy="110" r="44" fill="none" stroke="#e5e8db"/><path d="M125 22v176M37 110h176" stroke="#e9ebdf"/>';
  for (const view of coverage.views) {
    const angle = view.relative_azimuth_degrees, start = point(angle - 22.5), end = point(angle + 22.5), p = point(angle);
    svg += `<path d="M125 110 L${start[0]} ${start[1]} A77 77 0 0 1 ${end[0]} ${end[1]}Z" fill="#829574" opacity=".08"/><line x1="125" y1="110" x2="${p[0]}" y2="${p[1]}" stroke="#b2bea3"/><circle cx="${p[0]}" cy="${p[1]}" r="10" fill="#7f916f"/><text x="${p[0]}" y="${p[1] + 3.5}" text-anchor="middle" font-size="9" fill="white">${view.index}</text>`;
  }
  const p = point(next, 87);
  svg += `<line x1="125" y1="110" x2="${p[0]}" y2="${p[1]}" stroke="#e76739" stroke-dasharray="4 4"/><circle cx="${p[0]}" cy="${p[1]}" r="6" fill="#e76739"/><circle cx="125" cy="110" r="10" fill="#f1f1e6" stroke="#b5bfa7"/><path d="M121 110h8M125 106v8" stroke="#9eaa8f"/></svg>`;
  $('coverageChart').innerHTML = svg;
  $('nextAngle').innerHTML = `${Math.round(next)}<span>°</span>`;
  $('coverageScore').textContent = `${Math.round(coverage.angular_coverage_fraction * 100)}%`;
  $('nextDetail').textContent = `相对第 ${coverage.reference_view} 张照片，约 ${Math.round(next)}° 的方向`;
  $('coverageDescription').textContent = `已估计 ${coverage.pose_count} / ${coverage.input_count} 个相机位置。当前最大的方位缺口约 ${Math.round(coverage.largest_gap_degrees)}°，可以优先补拍橙色标记的方向。`;
}

async function showViewer(job) {
  window.__shoeboxViewerReady = false;
  $('resetView').disabled = true;
  $('viewerLoading').hidden = false;
  try {
    const GS = await import('gaussian-splats-3d');
    if (viewer) { await viewer.dispose(); viewer = null; }
    $('viewer').replaceChildren();
    const center = job.report.viewer_center || [0, 0, 0];
    let radius = job.report.viewer_radius || 2;
    const sphere = job.report.preview_framing?.sphere_radius;
    if (Number.isFinite(sphere) && sphere > 0) {
      // The vendored viewer uses a 50 degree vertical FOV. The video radius
      // instead depends on the inferred focal length and can make the shoe tiny.
      const aspect = $('viewer').clientWidth / Math.max(1, $('viewer').clientHeight);
      const halfFov = Math.atan(Math.tan(25 * Math.PI / 180) * Math.min(1, aspect));
      radius = sphere / Math.sin(halfFov * .82) / Math.sqrt(1 + .2 ** 2 + .12 ** 2);
    }
    viewer = new GS.Viewer({ rootElement: $('viewer'), cameraUp: [0, 1, 0],
      initialCameraLookAt: center, initialCameraPosition: [center[0] + radius * .2, center[1] + radius * .12, center[2] + radius],
      sharedMemoryForWorkers: window.crossOriginIsolated, gpuAcceleratedSort: false,
      ignoreDevicePixelRatio: true, sphericalHarmonicsDegree: 0,
      renderMode: GS.RenderMode.OnChange,
    });
    await viewer.addSplatScene(`/api/jobs/${job.id}/files/scene.splat`, {
      format: GS.SceneFormat.Splat, showLoadingUI: false, progressiveLoad: false,
      splatAlphaRemovalThreshold: 1, rotation: [-Math.SQRT1_2, 0, 0, Math.SQRT1_2],
    });
    viewer.renderer.setClearColor(0xf1f2e9, 1);
    viewer.start(); $('resetView').disabled = false;
    window.__shoeboxViewerReady = true;
  } catch (exc) {
    console.error('Viewer initialization failed', exc);
    error('当前浏览器未能打开交互视图。可以先查看环绕视频，或下载完整模型。');
    $('orbitVideo').hidden = false; $('orbitVideo').play().catch(() => {});
  } finally { $('viewerLoading').hidden = true; }
}

async function showResult(job) {
  currentJob = job; setBusy(true); $('progressPanel').hidden = true;
  const report = job.report, base = `/api/jobs/${job.id}/files/`;
  $('viewInputs').href = base + 'inputs.jpg'; $('viewInputs').hidden = false;
  $('metricTime').innerHTML = `${report.timings.total_seconds.toFixed(1)}<em>s</em>`;
  $('metricPoints').textContent = `${(report.gaussian_count / 10000).toFixed(1)}万`;
  $('metricMemory').innerHTML = `${(report.pipeline_peak_allocated_vram_gib ?? report.peak_allocated_vram_gib).toFixed(2)}<em>GB</em>`;
  $('metricSize').innerHTML = `${(report.ply_bytes / 1024 ** 2).toFixed(1)}<em>MB</em>`;
  const sample = ['official_sample', 'public_scan_preview'].includes(job.provenance);
  $('sampleCredit').hidden = !sample;
  $('resultSubtitle').textContent = sample ? '鞋类样本 · 用于验证重建流程' : `${job.display_name || '鞋款重建'} · ${report.input_count} 张照片`;
  $('resultNote').textContent = sample ? '公开鞋类样本用于验证流程，实拍效果仍需用自己的鞋子检验。' : '轻量预览保留基础颜色；完整 PLY 包含更多视角相关颜色信息。';
  $('modelLabel').textContent = sample ? '公开渲染样本 / 技术验证' : 'SHOEBOX / 3D VIEW';
  $('downloadPly').href = base + 'model.ply'; $('downloadPly').hidden = false;
  $('downloadReport').href = base + 'report.json'; $('downloadReport').hidden = false;
  $('orbitVideo').src = base + 'orbit.mp4'; $('orbitVideo').hidden = true;
  $('toggleVideo').disabled = false; $('deleteJob').hidden = false;
  $('warnings').replaceChildren(); $('warnings').hidden = !report.warnings.length;
  for (const notice of report.warnings) { const p = document.createElement('p'); p.textContent = notice; $('warnings').append(p); }
  if (!files.length || sample) {
    $('photoGrid').replaceChildren(); $('fileCount').textContent = `${report.input_count} / 8`;
    for (let i = 1; i <= report.input_count; i++) {
      const cell = document.createElement('div'); cell.className = 'photo';
      const image = document.createElement('img'); image.src = `/api/jobs/${job.id}/views/${i}`; image.alt = `重建输入视角 ${i}`;
      const n = document.createElement('span'); n.className = 'photo-number'; n.textContent = i;
      cell.append(image, n); $('photoGrid').append(cell);
    }
  }
  let coverage = report.coverage;
  // Earlier cached reports included weak PnP estimates. Check their diagnostics
  // before presenting angular advice, without rewriting historical artifacts.
  if (coverage && !coverage.pose_quality_gate) {
    try {
      const cameras = await request(base + 'cameras.json');
      const supported = new Set(cameras.indices.filter((_, i) => cameras.per_view?.[i]?.inlier_fraction >= .35).map(i => i + 1));
      if (supported.size < 2 || coverage.views.some(view => !supported.has(view.index))) coverage = null;
    } catch { coverage = null; }
  }
  showCoverage(coverage); showLandmarks(job); await showViewer(job); setBusy(false); $('deleteJob').hidden = false; await refreshCollection();
}
$('resetView').onclick = async () => {
  if (!currentJob || busy) return;
  setBusy(true); $('orbitVideo').hidden = true;
  await showViewer(currentJob); setBusy(false); $('deleteJob').hidden = false;
};
$('toggleVideo').onclick = () => {
  const video = $('orbitVideo'); video.hidden = !video.hidden;
  if (!video.hidden) video.play().catch(() => {}); else video.pause();
  $('toggleVideo').innerHTML = video.hidden ? '▶ <span>环绕视频</span>' : '◈ <span>交互模型</span>';
};
$('deleteJob').onclick = async () => {
  if (!currentJob || !confirm('删除本次上传的照片与重建结果？此操作无法恢复。')) return;
  try { await request(`/api/jobs/${currentJob.id}`, { method: 'DELETE' }); localStorage.removeItem('shoebox-last-job'); location.reload(); }
  catch (exc) { error(exc.message); }
};

async function refreshCollection() {
  const grid = $('collectionGrid');
  try {
    const data = await request('/api/collection'); grid.replaceChildren();
    $('collectionEmpty').hidden = data.items.length > 0;
    for (const item of data.items) {
      const link = document.createElement('a'); link.className = 'shoe-card'; link.href = `/?job=${item.id}`;
      const cover = document.createElement('img'); cover.src = item.cover; cover.alt = item.name; cover.loading = 'lazy';
      const name = document.createElement('strong'); name.textContent = item.name;
      const detail = document.createElement('span'); detail.textContent = `${['official_sample', 'public_scan_preview'].includes(item.provenance) ? '渲染样本' : '上传照片'} · ${item.input_count} 个视角`;
      link.append(cover, name, detail); grid.append(link);
    }
  } catch { $('collectionEmpty').textContent = '鞋柜列表暂时无法读取，上传重建仍可继续。'; }
}

try {
  const health = await request('/api/health');
  $('health').classList.add('online'); $('health').innerHTML = '<i></i>' + (health.reconstruction_paused ? '服务在线 · 重建暂停' : health.model_downloaded ? '重建服务在线' : '服务在线 · 模型准备中');
  await refreshCollection();
  const previous = new URLSearchParams(location.search).get('job') || localStorage.getItem('shoebox-last-job');
  if (previous && /^[a-f0-9]{32}$/.test(previous)) { try { const job = await request(`/api/jobs/${previous}`); setBusy(job.status !== 'complete'); await followJob(job); } catch { localStorage.removeItem('shoebox-last-job'); } }
} catch { $('health').textContent = '暂时无法连接服务'; error('无法连接重建服务，请检查本地应用是否已启动。'); }
