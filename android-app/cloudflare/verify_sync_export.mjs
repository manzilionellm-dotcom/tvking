// Vérification hors ligne des modules exportés. Aucun binding de production.
import assert from 'node:assert/strict';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import test from 'node:test';
import { createD1, fakeRealtimeHub } from './test_support/d1_sqlite.mjs';

if (process.argv.length !== 3) throw new Error('Dossier exporté attendu');
globalThis.fetch = () => { throw new Error('Réseau interdit dans le laboratoire'); };
const local = file => import(pathToFileURL(resolve(process.argv[2], file)).href);
const entry = await local('novatube4k-live-entry.js');
const atlas = await local('atlas-live.js');
const panel = await local('novatube4k-panel.js');
const mac = 'MK:00:00:00:EE:01';
const id = 'ord_fixture-0001';
const now = Date.now();

async function setup(t) {
  const env = createD1({ schema: false });
  t.after(() => env.db.close());
  await atlas.ensureOrderTables(env);
  env.db.prepare(`INSERT INTO box_orders (order_id, mac, kind, config_rev, state, created_at, updated_at)
    VALUES (?, ?, 'source', 1, 'sent', ?, ?)`).run(id, mac, now, now);
  env.db.prepare(`INSERT INTO source_revisions (mac, rev, state, panel_json, item_count, created_at)
    VALUES (?, 1, 'published', '[]', 0, ?)`).run(mac, now);
  return env;
}

test('accusés simultanés et intégrité de la révision sur le bundle', async (t) => {
  const env = await setup(t);
  const ack = (state, config_rev) => atlas.recordAck(env, mac, { state, config_rev, order_id: id });
  await Promise.all([ack('received'), ack('applied', 1)]);
  assert.equal(env.db.prepare('SELECT state FROM box_orders').get().state, 'applied');
  assert.equal(env.db.prepare('SELECT state FROM source_revisions').get().state, 'acknowledged');
  assert.equal((await ack('applied', 1)).body.changed, false);
});

test('rejet d’une révision erronée et absence de réception inventée', async (t) => {
  const env = await setup(t);
  const ack = rev => atlas.recordAck(env, mac, { state: 'applied', config_rev: rev, order_id: id });
  assert.equal((await ack(2)).status, 409);
  await ack(1);
  assert.equal(env.db.prepare('SELECT received_srv FROM box_orders').get().received_srv, null);
});

test('publication idempotente et conservation de l’identifiant du jumelage', async (t) => {
  const env = await setup(t);
  env.RT_HUB = fakeRealtimeHub(env, entry.RealtimeHub);
  for (let i = 0; i < 2; i++) {
    const saved = await atlas.notifyBox(env, mac, 'source', { persistedOrderId: id, traceId: 'fixture-0001' });
    assert.equal(saved, id);
  }
  const res = await env.RT_HUB.get(mac).fetch('https://hub/wait?after=0&timeout=200');
  const events = (await res.json()).box;
  assert.deepEqual(events.map(o => o.order_id), [id]);
  assert.equal(env.db.prepare('SELECT COUNT(*) AS n FROM box_orders').get().n, 1);
});

test('délai de validité et annulation de la remise NovaTube en cas de panne D1', async (t) => {
  const env = await setup(t);
  env.db.prepare(`INSERT INTO box_orders (order_id, mac, kind, state, created_at, updated_at)
    VALUES ('ord_test-stale', ?, 'reset', 'sent', ?, ?)`).run(mac, now - 700_000, now);
  const poll = async () => {
    const response = await panel.handleNovatube4kPanel('panel', new Request('https://fixture.invalid'),
      env, { mac }, {}, { ...atlas, relay: async () => Response.json({}) }, {});
    return response.json();
  };
  env.faults.add({ match: /UPDATE box_orders SET/ });
  assert.equal((await poll()).commands_ok, false);
  assert.equal(env.db.prepare('SELECT COUNT(*) n FROM novatube4k_order_delivery').get().n, 0);
  assert.deepEqual((await poll()).commands.map(o => o.order_id), [id]);
});
