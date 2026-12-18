import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import worker from './worker.js';
import { atlasDefaults, parseAtlasSettings, validExpiry } from './atlas_settings.js';

function setup() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec('CREATE TABLE licenses(id TEXT PRIMARY KEY, status TEXT, expires_at INTEGER, updated_at INTEGER, plan TEXT)');
  const db = { prepare(sql) {
    const st = sqlite.prepare(sql);
    function wrap(args) { return {
      async run() { const r = st.run(...args); return { meta: { changes: Number(r.changes) } }; },
      async first() { return st.get(...args) ?? null; },
    }; }
    return { ...wrap([]), bind: (...args) => wrap(args) };
  } };
  const secret = 'fixture-atlas-local';
  function jwt(role) {
    const data = [{ alg: 'HS256', typ: 'JWT' }, { sub: '1', role, exp: Math.floor(Date.now()/1000)+60 }]
      .map(x => Buffer.from(JSON.stringify(x)).toString('base64url')).join('.');
    return data + '.' + createHmac('sha256', secret).update(data).digest('base64url');
  }
  const route = (path, method, role, body) => worker.fetch(new Request('https://atlas.example.com' + path, {
    method, headers: role ? { Authorization: 'Bearer ' + jwt(role) } : {},
    body: body === undefined ? undefined : JSON.stringify(body),
  }), { ADMIN_SECRET: secret, DB: db }, { waitUntil() {} });
  return { route, sqlite };
}

test('la configuration rejette formats et textes non valides', () => {
  assert.equal(parseAtlasSettings({ ...atlasDefaults(), macVisible: 10 }), null);
  const a = atlasDefaults(); a.login.title = 'a\nb'; assert.equal(parseAtlasSettings(a), null);
  assert.equal(validExpiry(Date.now() - 1, Date.now()), false);
  assert.equal(validExpiry(2.5, 0), false);
});

test('Atlas propriétaire écrit et relit ; TV ne lit ni le brouillon ni le réglage privé', async () => {
  const { route } = setup();
  const cfg = { macVisible: 6, login: { enabled: false, title: 'Emotion TV', subtitle: 'Bienvenue', look: 'amber' } };
  const endpoint = '/api/v1/atlas-settings';
  assert.equal((await route(endpoint, 'GET')).status, 401);
  assert.equal((await route(endpoint, 'PUT', 'reseller', cfg)).status, 403);
  assert.equal((await route(endpoint, 'PUT', 'admin', cfg)).status, 403);
  assert.equal((await route(endpoint, 'PUT', 'super_admin', { ...cfg, macVisible: 0 })).status, 400);
  assert.deepEqual(await (await route(endpoint, 'GET', 'super_admin')).json(), atlasDefaults());
  assert.equal((await route(endpoint, 'PUT', 'super_admin', cfg)).status, 200);
  assert.deepEqual(await (await route(endpoint, 'GET', 'super_admin')).json(), cfg);
  assert.deepEqual(await (await route('/api/activation-appearance', 'GET')).json(), atlasDefaults().login);
  cfg.login.enabled = true;
  await route(endpoint, 'PUT', 'super_admin', cfg);
  assert.deepEqual(await (await route('/api/activation-appearance', 'GET')).json(), cfg.login);
  assert.equal((await route('/api/activation-appearance', 'PUT', undefined, cfg)).status, 400);
});

test('échéance précise : contrôle du rôle, conflit et aucune modification du forfait ou statut', async () => {
  const { route, sqlite } = setup();
  const t = Date.now() + 86400000;
  const insert = sqlite.prepare('INSERT INTO licenses VALUES (?,?,?,?,?)');
  insert.run('act', 'active', t, 0, 'monthly');
  insert.run('life', 'active', null, 0, 'lifetime');
  insert.run('frozen', 'frozen', t, 0, 'monthly');
  const body = { expires_at: t + 86400000, expected_expires_at: t };
  const post = (id, role, data=body) => route('/api/v1/licenses/' + id + '/expiration', 'PATCH', role, data);
  assert.equal((await post('act', 'reseller')).status, 403);
  assert.equal((await post('act', 'super_admin', { ...body, expires_at: 10 })).status, 400);
  for (const id of ['life', 'frozen', 'missing']) assert.equal((await post(id, 'super_admin')).status, 409);
  assert.equal((await post('act', 'super_admin')).status, 200);
  assert.equal((await post('act', 'super_admin')).status, 409);
  const row = sqlite.prepare('SELECT * FROM licenses WHERE id=?').get('act');
  assert.equal(row.expires_at, body.expires_at);
  assert.equal(row.status, 'active');
  assert.equal(row.plan, 'monthly');
  assert.equal(sqlite.prepare("SELECT expires_at FROM licenses WHERE id='life'").get().expires_at, null);
});
