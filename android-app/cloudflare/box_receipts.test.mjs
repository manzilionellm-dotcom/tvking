// Banc local uniquement. Les bases SQLite et les appareils sont éphémères.
import assert from 'node:assert/strict';
import test from 'node:test';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { createMacMailbox, handleBoxRoute, notifyBox } from './box_channel.js';
import { ensureOrderTables, latencyStats, ORDER_TTL_MS, recordAck } from './box_orders.js';

const MAC = 'MK:00:00:00:EE:01';
const ID = 'ord_fixture-0001';
const NOW = Date.now();

async function setup(t, state = 'sent') {
  const env = createD1({ schema: false });
  const { db } = env;
  t.after(() => db.close());
  await ensureOrderTables(env);
  db.prepare(`INSERT INTO box_orders (order_id, mac, kind, config_rev, state, created_at, t3_published, updated_at)
    VALUES (?, ?, 'source', 1, ?, ?, ?, ?)`).run(ID, MAC, state, NOW - 200, NOW - 100, NOW - 100);
  for (const rev of [1, 2]) {
    db.prepare(`INSERT INTO source_revisions (mac, rev, state, panel_json, item_count, created_at)
      VALUES (?, ?, 'published', '[]', 0, ?)`).run(MAC, rev, NOW - 200);
  }
  const ack = (state, fields = {}, now = NOW) => recordAck(env, MAC, { order_id: ID, state, ...fields }, now);
  const order = () => db.prepare('SELECT * FROM box_orders WHERE order_id=?').get(ID);
  const revision = (rev = 1) => db.prepare('SELECT state FROM source_revisions WHERE rev=?').get(rev).state;
  const send = async (orders) => {
    const request = new Request('https://fixture.invalid/api/box/ack/' + MAC,
      { method: 'POST', body: JSON.stringify({ orders }) });
    const response = await handleBoxRoute(request, env, ['api', 'box', 'ack', MAC]);
    return { status: response.status, ...await response.json() };
  };
  return { env, ack, order, revision, send };
}

for (const state of ['applied', 'failed']) {
  test('un accusé reçu concurrent ne perd jamais le résultat ' + state, async (t) => {
    const { ack, order, revision } = await setup(t, 'created');
    await Promise.all([ack('received'), ack(state, { config_rev: 1 }), ack(state, { config_rev: 1 })]);
    assert.equal(order().state, state);
    assert.equal(revision(), state === 'applied' ? 'acknowledged' : 'rejected_by_box');
    assert.equal(revision(2), 'published');
    assert.equal((await ack(state, { config_rev: 1 })).body.changed, false);
  });
}

test('deux résultats contradictoires simultanés ne peuvent valider deux états', async (t) => {
  const { ack, order, revision } = await setup(t);
  const results = await Promise.all(['applied', 'failed'].map(state => ack(state, { config_rev: 1 })));
  assert.equal(results.filter(r => r.body.changed).length, 1);
  assert.equal(revision(), order().state === 'applied' ? 'acknowledged' : 'rejected_by_box');
});

test('un accusé de liste doit prouver la bonne révision', async (t) => {
  const { ack, order, revision } = await setup(t);
  for (const config_rev of [2, undefined, true, '1.2']) {
    assert.ok((await ack('applied', { config_rev })).status >= 400);
    assert.equal(order().state, 'sent');
  }
  assert.equal((await ack('failed', { config_rev: 2 })).status, 409);
  assert.equal((await ack('applied', { config_rev: 1, result: 'refused' })).status, 409);
  assert.equal(revision(), 'published');
  assert.equal(revision(2), 'published');
  // Ancien client sans numéro de révision sur échec réseau.
  await ack('failed', { result: 'network' });
  assert.equal(order().state, 'failed');
  assert.equal(revision(), 'published');
});

test('panne D1 entre ordre et révision, nouvelle tentative HTTP puis rejeu', async (t) => {
  const { env, order, revision, send } = await setup(t);
  env.faults.add({ match: /UPDATE source_revisions/ });
  const body = [{ order_id: ID, state: 'applied', config_rev: 1 }];
  const failed = await send(body);
  assert.equal(failed.status, 503);
  assert.equal(failed.ok, false);
  assert.equal(order().state, 'sent');
  assert.equal(revision(), 'published');
  assert.equal((await send(body)).results[0].changed, true);
  assert.equal((await send(body)).results[0].changed, false);
  assert.equal(order().state, 'applied');
  assert.equal(revision(), 'acknowledged');
});

test('un accusé final seul ne fabrique ni réception, ni durée sur la TV', async (t) => {
  const { env, ack, order } = await setup(t);
  await ack('applied', { applied_at: NOW, config_rev: 1 });
  assert.equal(order().received_at, null);
  assert.equal(order().received_srv, null);
  const { segments } = (await latencyStats(env, NOW - 400)).source;
  assert.equal(segments.received.n, 0);
  assert.equal(segments.received_to_applied.n, 0);
  assert.equal(segments.box_apply.n, 0);
  assert.equal(segments.applied.p95, 100);
});

test('la réception explicite et le traitement restent mesurés séparément', async (t) => {
  const { env, ack, order } = await setup(t);
  await ack('received', { received_at: NOW - 13, config_rev: 1 }, NOW - 10);
  assert.equal(order().applied_rev, null);
  await ack('applied', { applied_at: NOW - 3, config_rev: 1 });
  const { segments } = (await latencyStats(env, NOW - 400)).source;
  assert.equal(segments.received.p95, 90);
  assert.equal(segments.box_apply.p95, 10);
  assert.equal(segments.received_to_applied.p95, 10);
});

test('aucune identité dans les avertissements et erreurs de listes', async (t) => {
  const { ack, order } = await setup(t);
  const logs = [];
  t.mock.method(console, 'log', (...args) => logs.push(args.join(' ')));
  await ack('invalid');
  await ack('received', { order_id: 'ord_other-device' });
  await ack('failed', { config_rev: 1,
    error_message: 'HTTP 403 https://fixture.invalid/live/testaccount/fixtureValue/42 ' + MAC + ' token=fixtureValue',
    result: 'https://fixture.invalid/testaccount/fixtureValue' });
  assert.ok(logs.length);
  assert.ok(logs.every(x => !x.includes(MAC) && !x.includes('ord_other-device')));
  assert.ok(order().error_message.includes('403'));
  assert.doesNotMatch(order().error_message + order().result, /testaccount|fixtureValue|MK:00/);
});

test('l’anneau de reconnexion ne rediffuse pas les ordres expirés', async () => {
  const entries = [
    { seq: 1, at: Date.now() - ORDER_TTL_MS - 1, type: 'reset', mac: MAC },
    { seq: 2, at: Date.now(), type: 'source', mac: MAC },
  ];
  const box = createMacMailbox({ get: async () => entries });
  assert.deepEqual((await box.since(0)).map(event => event.seq), [2]);
  assert.deepEqual((await box.wait(0, 200)).box.map(event => event.id), [2]);
});

test('la notification directe ne dépend pas du hub global', async () => {
  const { promise, resolve } = Promise.withResolvers();
  const started = [];
  const RT_HUB = {
    idFromName: id => id,
    get: () => ({ fetch: async url => {
      const path = new URL(url).pathname;
      started.push(path);
      if (path === '/device-notify') await promise;
      return Response.json({ seq: 1 });
    } }),
  };
  const pending = notifyBox({ RT_HUB }, MAC, 'activate');
  await new Promise(done => setImmediate(done));
  const direct = started.includes('/notify');
  resolve();
  await pending;
  assert.ok(direct);
});

test('une salve de la taille de l’anneau ne perd pas ses derniers accusés', async (t) => {
  const { send } = await setup(t);
  const item = { order_id: ID, state: 'received' };
  const batch = await send(Array(32).fill(item));
  assert.equal(batch.results.length, 32);
  assert.equal(batch.results.filter(r => r.changed).length, 1);
  assert.equal((await send(Array(33).fill(item))).status, 400);
});

test('une nouvelle publication du même identifiant conserve son numéro', async () => {
  const store = new Map();
  const box = createMacMailbox({ get: key => store.get(key), put: (key, value) => store.set(key, value) });
  const send = () => box.push('reset', MAC, { order_id: ID });
  const results = await Promise.all([send(), send(), send()]);
  assert.deepEqual(results.map(r => r.seq), [1, 1, 1]);
  assert.equal((await box.since(0)).length, 1);
});

test('panne révocable du hub, une seule reprise avec le même identifiant', async (t) => {
  const env = createD1();
  t.after(() => env.db.close());
  const calls = [];
  env.RT_HUB = {
    idFromName: id => id,
    get: () => ({ fetch: async (url, opts) => {
      if (new URL(url).pathname === '/notify') {
        calls.push(JSON.parse(opts.body).order_id);
        if (calls.length === 1) return new Response(null, { status: 503 });
      }
      return Response.json({ seq: 1 });
    } }),
  };
  const id = await notifyBox(env, MAC, 'activate');
  assert.ok(id);
  assert.deepEqual(calls, [id, id]);
  const order = env.db.prepare('SELECT * FROM box_orders WHERE order_id=?').get(id);
  assert.equal(order.state, 'sent');
  assert.equal(order.applied_srv, null);
});
