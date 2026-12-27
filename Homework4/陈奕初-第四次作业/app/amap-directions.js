import { readFile } from 'node:fs/promises';

function shanghaiPoint(value) {
  if (typeof value !== 'string' || !/^\d{3}\.\d{6},\d{2}\.\d{6}$/.test(value)) return false;
  const [lon, lat] = value.split(',').map(Number);
  return lon >= 120.8 && lon <= 122.26 && lat >= 30.59 && lat <= 32.01;
}

export async function amapDirections(input, configPath, fetcher = fetch) {
  if (!shanghaiPoint(input?.origin) || !shanghaiPoint(input?.destination)) return { status: 'unavailable' };
  let key = process.env.AMAP_WEB_SERVICE_KEY?.trim();
  if (!key) {
    try {
      const config = JSON.parse((await readFile(configPath, 'utf8')).replace(/^\uFEFF/, ''));
      key = config?.amapDirections?.apiKey?.trim();
    } catch { return { status: 'unconfigured' }; }
  }
  if (!key) return { status: 'unconfigured' };
  try {
    const url = new URL('https://restapi.amap.com/v3/direction/transit/integrated');
    url.search = new URLSearchParams({ key, origin: input.origin, destination: input.destination,
      city: '021', cityd: '021', strategy: '0', extensions: 'all' });
    const response = await fetcher(url, { redirect: 'error', signal: AbortSignal.timeout(4000) });
    if (!response.ok) return { status: 'unavailable' };
    const payload = await response.json();
    if (payload?.status === '1') {
      const transits = payload.route?.transits;
      return { status: 'ok', transits: Array.isArray(transits) ? transits.slice(0, 10) : [] };
    }
  } catch { /* Local routing remains available. */ }
  return { status: 'unavailable' };
}
