// Exercice local des routes de configuration rapide avec D1 et le canal
// temps réel. Démarrage avec « node novatube4k-pairing.workerd.mjs ».
// Un chemin facultatif permet de vérifier aussi un candidat assemblé.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Miniflare, Log, LogLevel } from 'miniflare';

const here = dirname(fileURLToPath(import.meta.url));
const file = resolve(process.argv[2] || join(here, 'novatube4k-entry.js'));
const random = () => randomBytes(32).toString('hex');
const admin = random(), key = random(), playlist = 'https://test.invalid/list.m3u?fixture=workerd';
let external = 0;
const mf = new Miniflare({
  host: '127.0.0.1', port: 0, modules: true, scriptPath: file, modulesRoot: dirname(file),
  modulesRules: [{ type: 'ESModule', include: ['**/*.js'] }],
  cf: false, compatibilityDate: '2025-05-01', d1Databases: { DB: 'novatube-pair-test' },
  durableObjects: { RT_HUB: { className: 'RealtimeHub', useSQLite: true } },
  bindings: {
    ADMIN_SECRET: admin, SECRETS_KEY: random(), DEVICE_TOKEN_SECRET: random(),
    ACCOUNT_ENCRYPTION_KEY: random(), PANEL_ORIGINS: 'https://panel.fixture.test',
  },
  outboundService: async () => { external++; return new Response(null, { status: 503 }); },
  log: new Log(LogLevel.WARN),
});

async function post(path, body, headers = {}) {
  const response = await mf.dispatchFetch('https://fixture.test' + path, {
    method: 'POST', headers: { 'content-type': 'application/json', 'cf-connecting-ip': '192.0.2.81', ...headers },
    body: JSON.stringify(body),
  });
  return { status: response.status, data: await response.json() };
}

function device(action, body = {}, installation = key) {
  return post('/api/novatube4k/' + action, { raw_mac: 'AABBCCDDEE81', ...body }, { 'X-Device-Key': installation });
}

try {
  await mf.ready;
  const db = await mf.getD1Database('DB');
  for (const sql of readFileSync(join(here, 'schema.sql'), 'utf8').split(/;\s*(?:\n|$)/)
    .map(line => line.replace(/^\s*--.*$/gm, '').trim()).filter(Boolean)) await db.prepare(sql).run();

  const first = await device('register');
  assert.equal(first.status, 200);
  assert.equal(first.data.active, true);
  assert.equal((await device('pairing/code', {}, random())).status, 401);
  const [a, b] = await Promise.all([device('pairing/code'), device('pairing/code')]);
  assert.equal(a.status, 200);
  assert.equal(b.status, 200);
  assert.equal(a.data.code, b.data.code);
  assert.match(a.data.code, /^\d{6}$/);
  assert.ok(a.data.expires_in > 0 && a.data.expires_in <= 600);

  const login = await post('/api/v1/auth/login', { email: 'admin', password: admin });
  assert.equal(login.status, 200);
  const activate = () => post('/api/v1/novatube4k/pairing/activate',
    { code: a.data.code, m3u_url: playlist },
    { authorization: 'Bearer ' + login.data.token, origin: 'https://panel.fixture.test' });
  const result = await Promise.all([activate(), activate()]);
  assert.deepEqual(result.map(r => r.status).sort(), [200, 404]);
  assert.equal((await db.prepare("SELECT COUNT(*) n FROM audit_logs WHERE action='novatube.pair'").first()).n, 1);
  assert.equal((await db.prepare('SELECT COUNT(*) n FROM source_revisions').first()).n, 1);
  assert.match((await db.prepare('SELECT m3u_url FROM device_sources').first()).m3u_url, /^enc1[.]/);

  // L'application lit précisément box[].kind et la révision livrée par state.
  const wait = await device('wait', { after: 0, timeout: 1000 });
  assert.ok(wait.data.box.some(order => order.kind === 'source' && order.id > 0));
  const state = await device('state');
  assert.equal(state.data.sources[0].m3u_url, playlist);
  assert.equal(state.data.expires_at, first.data.expires_at);
  assert.equal(state.data.source_rev, 1);
  assert.equal((await device('ack', { source_rev: 1, applied: true })).status, 200);
  assert.equal((await device('pairing/code')).status, 409);
  assert.equal((await db.prepare('SELECT state FROM source_revisions').first()).state, 'acknowledged');
  assert.equal(external, 0);
  console.log('OK workerd · première liste, concurrence, signal source, lecture et accusé de réception');
} finally {
  await mf.dispose();
}
