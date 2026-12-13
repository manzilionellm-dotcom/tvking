// Les routes réelles du Worker sur une base SQLite isolée. Aucun accès réseau.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createD1, fakeRealtimeHub } from './test_support/d1_sqlite.mjs';
import worker, { RealtimeHub } from './novatube4k-entry.js';

const RAW = 'AA030408090A', KEY = 'bc'.repeat(32);
const PATH = '/api/v1/novatube4k/pairing/activate';
const PLAYLIST = 'https://test.invalid/list?username=private&password=fixture';
async function setup(t, jitterMs = 0) {
  const { db, DB, faults } = createD1({ jitterMs,
    extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  const env = { DB, ADMIN_SECRET: crypto.randomUUID(), SECRETS_KEY: crypto.randomUUID(),
    ACCOUNT_ENCRYPTION_KEY: crypto.randomUUID(), DEVICE_TOKEN_SECRET: crypto.randomUUID(),
    PANEL_ORIGINS: 'https://panel.fixture.test' };
  env.RT_HUB = fakeRealtimeHub(env, RealtimeHub);
  const pending = [], outbound = [];
  const ctx = { waitUntil(p) { pending.push(p); } };
  t.mock.method(globalThis, 'fetch', async () => { outbound.push(1); return Response.error(); });
  t.after(() => { db.close(); assert.deepEqual(outbound, []); });
  async function send(path, input, headers = {}, method = 'POST') {
    const response = await worker.fetch(new Request('https://fixture.test' + path,
      { method, headers: { 'content-type': 'application/json', 'cf-connecting-ip': '192.0.2.12', ...headers },
        body: JSON.stringify(input) }), env, ctx);
    while (pending.length) await Promise.all(pending.splice(0));
    return { status: response.status, headers: response.headers, body: await response.json() };
  }
  const login = await send('/api/v1/auth/login', { email: 'admin', password: env.ADMIN_SECRET });
  const token = { authorization: 'Bearer ' + login.body.token };
  const device = (p, key = KEY, raw = RAW, extra = {}) => send('/api/novatube4k/' + p,
    { raw_mac: raw, ...extra }, { 'X-Device-Key': key });
  const issue = (...args) => device('pairing/code', ...args);
  const activate = (code, extra = {}, headers = token) => send(PATH,
    { code, m3u_url: PLAYLIST, label: 'Famille', ...extra }, headers);
  const reg = await device('register');
  assert.equal(reg.status, 200);
  const rows = table => db.prepare('SELECT * FROM ' + table).all();
  return { db, env, faults, send, token, issue, device, activate, rows, mac: reg.body.mac };
}

test('première liste de bout en bout, sans débit ni prolongation, état puis ACK', async t => {
  const f = await setup(t);
  const before = f.rows('licenses');
  const first = await f.issue();
  assert.equal(first.status, 200);
  assert.match(first.headers.get('cache-control'), /no-store/);
  const { code, expires_in } = first.body;
  assert.match(code, /^\d{6}$/);
  assert.ok(expires_in > 0 && expires_in <= 600);
  assert.equal((await f.issue()).body.code, code);
  const result = await f.activate(code);
  assert.equal(result.status, 200, JSON.stringify(result.body));
  assert.deepEqual(result.body, { ok: true, activated: true, source_rev: 1 });
  assert.deepEqual(f.rows('licenses'), before);
  assert.equal(f.rows('novatube4k_pairings')[0].encrypted_code, null);
  const serialized = JSON.stringify(['audit_logs', 'source_revisions', 'device_sources', 'box_orders'].map(f.rows));
  assert.ok(!serialized.includes(PLAYLIST));
  assert.ok(f.rows('device_sources')[0].m3u_url.startsWith('enc1.'));
  assert.equal(f.rows('box_orders').filter(r => r.kind === 'source').length, 1);
  assert.equal((await f.activate(code)).status, 404);
  assert.equal((await f.issue()).status, 409);
  const state = (await f.device('state')).body;
  assert.equal(state.source_rev, 1);
  assert.equal(state.sources[0].m3u_url, PLAYLIST);
  assert.equal(state.sources[0].label, 'Famille');
  assert.equal((await f.device('ack', KEY, RAW, { source_rev: 1, applied: true })).status, 200);
  assert.equal(f.rows('source_revisions')[0].state, 'acknowledged');
  assert.equal((await f.send('/api/device-source/' + f.mac, undefined, {}, 'GET')).status, 401);
});

test('liaison authentifiée, origine, rôle, protocoles et absence de fuite', async t => {
  const f = await setup(t);
  assert.equal((await f.issue('ab'.repeat(32))).status, 401);
  assert.equal((await f.issue(KEY, 'AA030408090B')).status, 401);
  const { code } = (await f.issue()).body;
  assert.equal((await f.activate(code, {}, {})).status, 401);
  assert.equal((await f.activate(code, {}, { ...f.token, origin: 'https://other.invalid' })).status, 403);
  const email = 'reseller@fixture.invalid', password = 'Aa1-' + crypto.randomUUID();
  const created = await f.send('/api/v1/resellers', { email, password, name: 'Test' }, f.token);
  assert.equal(created.status, 201);
  const login = await f.send('/api/v1/auth/reseller/login', { email, password });
  assert.equal(login.status, 200);
  assert.equal((await f.activate(code, {}, { authorization: 'Bearer ' + login.body.token })).status, 403);
  for (const input of [{ code: 123456 }, { code: '12345' }, { m3u_url: 'file:///path' },
    { m3u_url: 'https://u:p@fixture.test' }, { mac: f.mac }, { label: PLAYLIST }]) {
    const bad = await f.activate(code, input);
    assert.equal(bad.status, 400);
    assert.deepEqual(bad.body, { ok: false, error: 'invalid_request' });
  }
  assert.equal(f.rows('device_sources').length, 0);
});

test('début par zéro, collision entre appareils puis réattribution à la bonne TV', async t => {
  const f = await setup(t);
  const second = 'AA030409090A';
  assert.equal((await f.device('register', KEY, second)).status, 200);
  const random = crypto.getRandomValues.bind(crypto);
  const sequence = [38, 38, 39];
  t.mock.method(crypto, 'getRandomValues', array => {
    if (array instanceof Uint32Array && array.length === 1 && sequence.length) {
      array[0] = sequence.shift(); return array;
    }
    return random(array);
  });
  const a = (await f.issue()).body, b = (await f.issue(KEY, second)).body;
  assert.equal(a.code, '000038');
  assert.equal(b.code, '000039');
  assert.equal((await f.activate(b.code)).status, 200);
  assert.deepEqual((await f.device('state')).body.sources, []);
  assert.equal((await f.device('state', KEY, second)).body.sources[0].m3u_url, PLAYLIST);
});

test('expiration, renouvellement sans remplacement et quota par compte sur plusieurs IP', async t => {
  const f = await setup(t);
  const first = (await f.issue()).body.code;
  f.db.prepare('UPDATE novatube4k_pairings SET expires_at = ?').run(Date.now() - 10);
  const expired = await f.activate(first);
  assert.equal(expired.status, 404);
  const second = (await f.issue()).body.code;
  assert.notEqual(first, second);
  for (let i = 0; i < 5; i++) {
    const wrong = await f.activate(first, {}, { ...f.token, 'cf-connecting-ip': '192.0.2.' + (i + 1) });
    assert.equal(wrong.status, 404);
  }
  assert.equal((await f.activate(second)).status, 429);
  assert.equal(f.rows('device_sources').length, 0);
  f.db.prepare('UPDATE novatube4k_pair_limits SET starts = 0').run();
  assert.equal((await f.activate(second)).status, 200);
});

test('double clic concurrent, une liste et un seul accusé de publication', async t => {
  const f = await setup(t, 2);
  const codes = await Promise.all(Array.from({ length: 4 }, () => f.issue()));
  assert.ok(codes.every(r => r.status === 200));
  assert.equal(new Set(codes.map(r => r.body.code)).size, 1);
  const requests = await Promise.all([f.activate(codes[0].body.code), f.activate(codes[1].body.code)]);
  assert.deepEqual(requests.map(r => r.status).sort(), [200, 404]);
  assert.equal(f.rows('audit_logs').filter(row => row.action === 'novatube.pair').length, 1);
  assert.equal(f.rows('device_sources').length, 1);
  assert.equal(f.rows('source_revisions').length, 1);
});

test('panne d’audit annule liste, révision et consommation du code', async t => {
  const f = await setup(t);
  const { code } = (await f.issue()).body;
  f.faults.add({ match: /INSERT INTO audit_logs[\s\S]+novatube\.pair/, times: 1, when: 'after' });
  assert.equal((await f.activate(code)).status, 503);
  assert.equal(f.rows('device_sources').length, 0);
  assert.equal(f.rows('source_revisions').length, 0);
  assert.equal((await f.issue()).body.code, code);
  assert.equal((await f.activate(code)).status, 200);
});

test('changement de clé, expiration et blocage avant publication interdisent la livraison', async t => {
  const f = await setup(t);
  const { code } = (await f.issue()).body;
  f.db.exec("UPDATE devices SET block_status='banned'");
  assert.equal((await f.issue()).status, 403);
  assert.equal((await f.activate(code)).status, 422);
  f.db.exec("UPDATE devices SET block_status=NULL; UPDATE licenses SET status='expired'");
  assert.equal((await f.issue()).status, 422);
  assert.equal((await f.activate(code)).status, 422);
  f.db.exec("UPDATE licenses SET status='active'; UPDATE novatube4k_devices SET device_key_hash='other'");
  assert.equal((await f.activate(code)).status, 404);
  assert.equal(f.rows('device_sources').length, 0);
  assert.equal(f.rows('novatube4k_pairings')[0].used_at, null);
});

test('chiffrement indispensable et aucune liste existante ne peut être remplacée', async t => {
  const f = await setup(t);
  const key = f.env.SECRETS_KEY;
  delete f.env.SECRETS_KEY;
  assert.equal((await f.issue()).status, 503);
  f.env.SECRETS_KEY = key;
  const { code } = (await f.issue()).body;
  delete f.env.SECRETS_KEY;
  assert.equal((await f.activate(code)).status, 503);
  f.env.SECRETS_KEY = key;
  f.env.KV_7MOTION = { get: async () => JSON.stringify({ playlists: [{ type: 'm3u' }] }) };
  assert.equal((await f.activate(code)).status, 409);
  delete f.env.KV_7MOTION;
  f.db.prepare("INSERT INTO device_sources (mac, type, origin, updated_at) VALUES (?, 'm3u', 'self', 1)").run(f.mac);
  assert.equal((await f.activate(code)).status, 409);
  assert.equal((await f.issue()).status, 409);
  assert.equal(f.rows('device_sources')[0].origin, 'self');
  assert.equal(f.rows('source_revisions').length, 0);
});
