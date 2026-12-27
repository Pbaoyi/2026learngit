import http, { createServer } from 'node:http';
import { readFile, stat } from 'node:fs/promises';
import { dirname, extname, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { gzip } from 'node:zlib';
import { modelEndpoints } from './src/core/llm.js';
import { transitInfo } from './transit-info.js';
import { amapDirections } from './amap-directions.js';
import dataFiles from './static-data.json' with { type: 'json' };

const app = dirname(fileURLToPath(import.meta.url));
const data = resolve(app, '../data');
const compress = promisify(gzip);
const assets = new Set(dataFiles);
const types = {
  '.html': 'text/html; charset=utf-8', '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.geojson': 'application/geo+json; charset=utf-8', '.gz': 'application/gzip',
};
const compressed = new Map();
const modelFile = process.env.PLANNER_MODEL_CONFIG || resolve(app, 'model.config.json');
const transitFile = process.env.PLANNER_TRANSIT_CONFIG || resolve(app, 'transit.config.json');
http.setGlobalProxyFromEnv?.();

function json(response, code, value) {
  response.writeHead(code, { 'content-type': types['.json'], 'cache-control': 'no-store' });
  response.end(JSON.stringify(value));
}

async function modelConfig() {
  const config = JSON.parse((await readFile(modelFile, 'utf8')).replace(/^\uFEFF/, ''));
  const endpoint = config.endpoint?.trim();
  const model = config.model?.trim();
  if (!endpoint && !model) return null;
  if (!model) throw new Error('请填写 model.config.json 中的 model。');
  return { endpoints: modelEndpoints(endpoint), model, apiKey: config.apiKey?.trim() || '',
    planningMode: ['online', 'offline'].includes(config.planningMode) ? config.planningMode : '' };
}

function providerError(status, info) {
  const diagnostic = [info?.error?.code, info?.error?.type, info?.error?.message].join(' ');
  if (/model.not.found|invalid.model|unknown.model/i.test(diagnostic)) return '服务商找不到该模型。请将 model 改为服务商提供的模型 ID。';
  if (status === 401) return '模型 API 拒绝认证（HTTP 401）。请检查配置的 API 密钥。';
  if (status === 403) return '模型 API 拒绝访问（HTTP 403）。请检查密钥的模型权限。';
  if (status === 429) return '模型 API 请求超限（HTTP 429）。请检查额度或稍后重试。';
  if (status === 404 || status === 405) return `未找到兼容的 Chat Completions 路径（HTTP ${status}）。请检查 endpoint。`;
  return `模型 API 返回 HTTP ${status}。请检查所选模型是否支持 Chat Completions。`;
}

function networkError(error) {
  const code = error.cause?.code;
  if (error.name === 'TimeoutError' || code === 'UND_ERR_CONNECT_TIMEOUT') return '连接模型超时。请检查网络或系统代理。';
  if (code === 'ENOTFOUND' || code === 'EAI_AGAIN') return '无法解析模型服务的域名。请检查 endpoint 和 DNS。';
  if (/CERT|TLS|SSL/.test(code || '')) return '模型服务的 HTTPS 握手或证书验证失败。';
  if (/ECONNREFUSED|ENETUNREACH|EHOSTUNREACH|ECONNRESET/.test(code || '')) return '模型网络连接失败。请检查服务器端口或系统代理。';
  return '无法建立到模型服务的连接。请在「模型接入」测试，或改用离线规划。';
}

async function plannerBody(request, response) {
  if (request.headers.host !== `127.0.0.1:${server.address().port}`
    || request.headers.origin !== `http://${request.headers.host}`
    || request.headers['x-planner-request'] !== '1'
    || !request.headers['content-type']?.startsWith('application/json')) {
    json(response, 403, { error: '仅允许从规划界面调用。' });
    return;
  }
  let body = '';
  request.setEncoding('utf8');
  for await (const chunk of request) {
    body += chunk;
    if (body.length > 64000) {
      json(response, 413, { error: '请求内容过长' });
      return;
    }
  }
  try {
    return JSON.parse(body) ?? {};
  } catch {
    json(response, 400, { error: '请求格式无效' });
  }
}

async function chat(request, response) {
  const input = await plannerBody(request, response);
  if (input === undefined) return;
  let config;
  try { config = await modelConfig(); } catch {
    return json(response, 503, { error: '请检查本地 model.config.json 中的 JSON、接口地址和模型名。' });
  }
  if (!config) return json(response, 503, { error: '请先填写本地 model.config.json。' });
  if (!Array.isArray(input?.messages) || !input.messages.length) {
    return json(response, 400, { error: '模型消息格式无效。' });
  }
  try {
    const signal = AbortSignal.timeout(65_000);
    const body = JSON.stringify({ model: config.model, messages: input.messages, stream: false });
    for (const [i, endpoint] of config.endpoints.entries()) {
      const upstream = await fetch(endpoint, {
        method: 'POST', redirect: 'manual', signal, body,
        headers: { 'content-type': 'application/json', ...(config.apiKey && { authorization: 'Bearer ' + config.apiKey }) },
      });
      const type = upstream.headers.get('content-type') || '';
      const data = await upstream.json().catch(() => null);
      const wrongPath = ((upstream.status === 404 || upstream.status === 405) && !data?.error)
        || upstream.ok && type.includes('text/html');
      if (wrongPath && i + 1 < config.endpoints.length) continue;
      if ([301, 302, 303, 307, 308].includes(upstream.status)) {
        return json(response, 502, { error: '模型 API 返回重定向。请在 endpoint 填写最终的 API 地址。' });
      }
      if (!upstream.ok) return json(response, 502, { error: providerError(upstream.status, data) });
      if (!data || !Array.isArray(data.choices)) {
        return json(response, 502, { error: '模型地址返回了网页或非 Chat Completions 响应。请检查 endpoint 路径。' });
      }
      return json(response, 200, data);
    }
  } catch (error) {
    return json(response, error.name === 'TimeoutError' ? 504 : 502, { error: networkError(error) });
  }
}

function staticPath(url) {
  if (url === '/') return resolve(app, 'index.html');
  if (url === '/styles.css') return resolve(app, 'styles.css');
  if (url.startsWith('/data/') && assets.has(url.slice(6))) return resolve(data, url.slice(6));
  if (url.startsWith('/src/') && extname(url) === '.js') {
    const folder = resolve(app, 'src');
    const path = resolve(folder, url.slice(5));
    if (path.startsWith(folder + sep)) return path;
  }
}

const server = createServer(async (request, response) => {
  try {
    const url = new URL(request.url, 'http://localhost').pathname;
    if (url === '/api/model' && request.method === 'GET') {
      try {
        const config = await modelConfig();
        return json(response, 200, { model: config?.model || '', planningMode: config?.planningMode || '' });
      } catch (error) {
        return json(response, 200, { model: '', error: error.code === 'ENOENT'
          ? '' : '模型配置格式无效，请检查 model.config.json。' });
      }
    }
    if (url === '/api/chat' && request.method === 'POST') return await chat(request, response);
    if (['/api/transit-info', '/api/amap-directions'].includes(url) && request.method === 'POST') {
      const input = await plannerBody(request, response);
      if (input !== undefined) {
        const lookup = url === '/api/amap-directions' ? amapDirections : transitInfo;
        return json(response, 200, await lookup(input, transitFile));
      }
      return;
    }
    if (!['GET', 'HEAD'].includes(request.method)) return json(response, 405, { error: '请求方法无效' });
    const file = staticPath(decodeURIComponent(url));
    if (!file) return json(response, 404, { error: '页面不存在' });
    const info = await stat(file);
    const headers = { 'content-type': types[extname(file)], 'cache-control': 'no-cache', vary: 'Accept-Encoding' };
    let body;
    if (extname(file) !== '.gz' && info.size > 10000 && /\bgzip\b/.test(request.headers['accept-encoding'] || '')) {
      if (compressed.get(file)?.mtime !== info.mtimeMs) {
        const promise = readFile(file).then(compress).catch((error) => {
          compressed.delete(file);
          throw error;
        });
        compressed.set(file, { mtime: info.mtimeMs, promise });
      }
      body = await compressed.get(file).promise;
      headers['content-encoding'] = 'gzip';
    } else {
      body = await readFile(file);
    }
    response.writeHead(200, { ...headers, 'content-length': body.length });
    response.end(request.method === 'HEAD' ? undefined : body);
  } catch (error) {
    json(response, error.code === 'ENOENT' ? 404 : 500, { error: '资源暂不可用' });
  }
});

const desktop = process.env.PLANNER_DESKTOP === '1';
const host = '127.0.0.1';
if (desktop) {
  // The launcher holds this pipe open for the lifetime of the desktop window.
  process.stdin.once('end', () => process.exit(0));
  process.stdin.resume();
  server.once('error', (error) => {
    if (error.code !== 'EADDRINUSE') throw error;
    server.listen(0, host);
  });
}
server.on('listening', () => {
  const { port } = server.address();
  console.log(desktop ? `PLANNER_READY ${port}` : `上海公共交通出行规划  http://${host}:${port}/`);
});
server.listen(desktop ? 4210 : Number(process.env.PORT || 4173), host);
