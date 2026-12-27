import { readFile } from 'node:fs/promises';

const PROVIDERS = ['suishenxing', 'amap'];
const EMPTY = { arrivals: [], bikes: [] };

function configuredEndpoint(value) {
  const url = new URL(value);
  const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
  if (url.username || url.password || url.hash || (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback))) {
    throw new Error('Invalid transit endpoint');
  }
  return url;
}

function recognizedRows(input, key) {
  return (Array.isArray(input?.[key]) ? input[key] : []).slice(0, 16)
    .filter((row) => typeof row?.key === 'string' && row.key.length <= 80 && Number.isFinite(Date.parse(row.at)));
}

export async function transitInfo(input, configPath, fetcher = fetch) {
  const bus = recognizedRows(input, 'bus'), bike = recognizedRows(input, 'bike');
  if (!bus.length && !bike.length) return EMPTY;
  let settings;
  try { settings = JSON.parse((await readFile(configPath, 'utf8')).replace(/^\uFEFF/, '')); } catch { return EMPTY; }
  const providers = Array.isArray(settings?.providers) ? settings.providers : [];
  const arrivals = new Map(), bikes = new Map();
  const now = Date.now();
  const validDeparture = (value) => typeof value === 'string' && Date.parse(value) >= now - 120000 && Date.parse(value) <= now + 2700000;
  for (const name of PROVIDERS) {
    const config = providers.find((p) => p?.name === name && typeof p.endpoint === 'string' && p.endpoint.trim());
    if (!config) continue;
    const busRows = bus.filter(({ key }) => !arrivals.has(key));
    const bikeRows = bike.filter(({ key }) => !bikes.has(key));
    if (!busRows.length && !bikeRows.length) break;
    const busKeys = new Set(busRows.map(({ key }) => key));
    const bikeKeys = new Set(bikeRows.map(({ key }) => key));
    try {
      const response = await fetcher(configuredEndpoint(config.endpoint), { method: 'POST', redirect: 'error',
        signal: AbortSignal.timeout(1650), headers: { 'content-type': 'application/json',
          ...(config.apiKey && { authorization: 'Bearer ' + config.apiKey }) },
        body: JSON.stringify({ bus: busRows, bike: bikeRows }) });
      if (!response.ok || Number(response.headers.get('content-length')) > 1048576) continue;
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let size = 0, content = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > 1048576) { await reader.cancel(); throw new Error('Transit response too large'); }
        content += decoder.decode(value, { stream: true });
      }
      const payload = JSON.parse(content + decoder.decode());
      for (const item of Array.isArray(payload?.arrivals) ? payload.arrivals : []) {
        if (!busKeys.has(item?.key) || arrivals.has(item.key) || !Array.isArray(item.departures)) continue;
        const departures = item.departures.filter(validDeparture).slice(0, 12);
        if (departures.length) arrivals.set(item.key, { key: item.key, provider: name, departures });
      }
      for (const item of Array.isArray(payload?.bikes) ? payload.bikes : []) {
        if (bikeKeys.has(item?.key) && !bikes.has(item.key) && typeof item.available === 'boolean') {
          bikes.set(item.key, { key: item.key, provider: name, available: item.available });
        }
      }
    } catch { /* The next provider or the local data can answer the unanswered rows. */ }
  }
  return { arrivals: [...arrivals.values()], bikes: [...bikes.values()] };
}
