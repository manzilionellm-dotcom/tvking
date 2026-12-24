// SQLite en mémoire uniquement. Rejouable aussi contre une copie locale du Worker.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pathToFileURL } from 'node:url';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { ensureNovatubeCommerceSchema } from './novatube4k-commerce.js';

const { default: worker } = await import(process.env.ATLAS_COMMERCE_ENTRY ?
  pathToFileURL(process.env.ATLAS_COMMERCE_ENTRY).href : './novatube4k-entry.js');
const DAY = 86400000;
async function fixture(t) {
  t.mock.method(globalThis, 'fetch', () => assert.fail('Réseau interdit'));
  const { DB, db, faults } = createD1({ extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  const env = { DB, ADMIN_SECRET: crypto.randomUUID(), SECRETS_KEY: crypto.randomUUID(),
    ACCOUNT_ENCRYPTION_KEY: crypto.randomUUID(), DEVICE_TOKEN_SECRET: crypto.randomUUID() };
  t.after(() => db.close());
  const now = Date.now();
  let token;
  async function api(path, body, auth = token, expected = 200) {
    const headers = { 'content-type': 'application/json' };
    if (auth) headers.authorization = 'Bearer ' + auth;
    const r = await worker.fetch(new Request('https://fixture.test/api/v1/' + path, {
      method: body ? 'POST' : 'GET', headers, body: body && JSON.stringify(body),
    }), env, { waitUntil() {} });
    assert.equal(r.status, expected, path);
    return r.json();
  }
  token = (await api('auth/login', { email: 'admin', password: env.ADMIN_SECRET })).token;
  db.exec("INSERT INTO apps (id,name,package_name,created_at,updated_at) VALUES ('app','Démo','test.demo',1,1)");
  const lic = (id, status, plan, exp, reseller = null) => {
    db.prepare('INSERT INTO customers (id,name,reseller_id,created_at,updated_at) VALUES (?, ?, ?,1,1)').run(id, id, reseller);
    db.prepare('INSERT INTO devices (id,customer_id,mac,first_seen_at,last_seen_at,reseller_id) VALUES (?, ?, ?, 1, 1, ?)').run(id, id, 'mac-' + id, reseller);
    db.prepare("INSERT INTO licenses (id,customer_id,device_id,app_id,status,plan,started_at,expires_at,created_at,updated_at,reseller_id) VALUES (?,?,?,'app',?,?,1,?,?,1,?)")
      .run(id, id, id, status, plan, exp, now, reseller);
  };
  const payment = (id, { amount = 100, currency = 'EUR', gateway = 'stripe', ref = id,
      status = 'succeeded', paid = now, license = null, meta = null } = {}) =>
    db.prepare('INSERT INTO payments(id,amount_cents,currency,gateway,gateway_payment_id,status,created_at,paid_at,license_id,metadata_json) VALUES (?,?,?,?,?,?,?,?,?,?)')
      .run(id, amount, currency, gateway, ref, status, now, paid, license, meta);
  return { api, db, env, faults, now, lic, payment };
}

test('Même statut avant filtrage, avant pagination et dans les deux rapports', async t => {
  const { api, lic, now } = await fixture(t);
  const soon = Math.floor((now + DAY) / 1000);
  lic('a', 'active', 'trial10', soon);
  lic('b', 'frozen', 'monthly', soon);
  lic('c', 'banned', 'monthly', now - DAY);
  lic('d', 'active', 'yearly', now - DAY);
  lic('e', 'active', 'yearly', soon);
  lic('f', 'expired', 'yearly', soon);
  lic('g', 'active', 'lifetime', null);
  lic('h', 'inactive', 'custom', 0);
  lic('i', 'active', 'trial', null);
  lic('j', 'active', 'monthly', 0);
  lic('k', 'pending', 'monthly', now - DAY);
  const stats = await api('stats/overview');
  assert.equal(stats.active_licenses, 3);
  assert.equal(stats.expired_licenses, 3);
  assert.equal(stats.expiring_7d, 2);
  assert.equal(stats.active_trials, 1);
  assert.equal(stats.active_non_trial, 2);
  const expired = await api('licenses?status=expired&limit=1');
  assert.equal(expired.total, 3);
  assert.equal(expired.items[0].status, 'expired');
  const active = await api('licenses?status=active');
  assert.deepEqual(active.items.map(l => l.id).sort(), ['a','e','g']);
  const { money } = await api('insights');
  assert.equal(money.expiring7d, stats.expiring_7d);
  assert.equal(money.nonTrialActive, 2);
  assert.equal(money.nonTrialExpired, 3);
  assert.equal(money.paidActive, 0);
  assert.equal(money.newPaid30, 0);
  assert.equal(stats.payments_30d.confirmed, 0);
});

test('Le compteur dépasse 200 et le détail reste borné', async t => {
  const { api, lic, now } = await fixture(t);
  for (let i = 0; i < 204; i++) lic('a' + i, 'active', 'monthly', now + DAY);
  const { money } = await api('insights');
  assert.equal(money.expiring7d, 204);
  assert.equal(money.expiring.length, 200);
  assert.equal((await api('stats/overview')).expiring_7d, 204);
});

test('Devise, secondes, rejets, crédits internes, doublons et absence de référence', async t => {
  const { api, payment, lic, now } = await fixture(t);
  lic('a', 'active', 'lifetime', null);
  payment('sec', { paid: Math.floor(now / 1000), license: 'a' });
  payment('usd', { amount: 350, currency: 'usd' });
  payment('credits', { gateway: 'reseller_credit' });
  payment('future', { paid: now + DAY });
  payment('old', { paid: now - 31 * DAY });
  payment('dup1', { ref: 'duplicate' });
  payment('dup2', { ref: 'duplicate' });
  payment('no-ref', { ref: null });
  payment('no-time', { paid: null });
  for (const status of ['pending', 'failed', 'refunded']) payment(status, { status });
  const stats = await api('stats/overview');
  assert.equal(stats.revenue_30d_cents, 100);
  assert.equal(stats.payments_30d.confirmed, 2);
  assert.equal(stats.payments_30d.unresolved, 5);
  assert.deepEqual(stats.payments_30d.by_currency, [
    { currency: 'EUR', count: 1, cents: 100 }, { currency: 'USD', count: 1, cents: 350 },
  ]);
  assert.equal(JSON.stringify(stats).includes('duplicate'), false);
  const { money } = await api('insights');
  assert.equal(money.paidActive, 1);
  assert.equal(money.newPaid30, 1);
});

test('Rapprocher le mode, la devise et le montant, même pour une commande à vérifier', async t => {
  const { api, db, env, payment, now } = await fixture(t);
  await ensureNovatubeCommerceSchema(env);
  const order = db.prepare(`INSERT INTO novatube4k_purchase_orders
    (id,app_id,mac,device_id,customer_id,license_id,amount_minor,currency,duration_days,term,live_mode,state,
     payment_intent,license_status,license_plan,license_updated_at,created_at,expires_at,paid_at)
    VALUES (?,'app','mac','d','c','l',999,'EUR',365,'yearly',?,?,?,'expired','trial',1,1,1,?)`);
  for (const id of ['test', 'bad', 'review', 'orphan', 'good']) {
    order.run(id, id === 'test' ? 0 : 1, id === 'review' ? 'review' : 'paid', id, now);
    if (id !== 'orphan') payment('pay_' + id, { ref: id, amount: id === 'bad' ? 100 : 999, meta: JSON.stringify({order_id:id}) });
  }
  const stats = await api('stats/overview');
  assert.equal(stats.revenue_30d_cents, 1998);
  assert.equal(stats.payments_30d.matched_orders, 2);
  assert.equal(stats.payments_30d.fulfillment_review, 1);
  assert.equal(stats.payments_30d.unmatched_orders, 2);
  assert.equal(stats.payments_30d.excluded_test, 1);
  assert.equal(stats.payments_30d.unresolved, 1);
});

test('Une panne du journal reste distincte d’un montant nul', async t => {
  const { api, db } = await fixture(t);
  db.exec('DROP TABLE payments');
  const stats = await api('stats/overview');
  assert.equal(stats.revenue_30d_cents, null);
  assert.equal(stats.payments_30d.available, false);
  const { money, unavailable } = await api('insights');
  assert.equal(money.paidActive, null);
  assert.equal(money.nonTrialActive, 0);
  assert.ok(unavailable.includes('payments'));
});

test('Isolation du revendeur et réserve des données financières au propriétaire', async t => {
  const { api, db, payment, lic, now } = await fixture(t);
  const email = crypto.randomUUID() + '@example.test', password = 'Test9Aa!' + crypto.randomUUID();
  const r = await api('resellers', { email, password, name: 'Test' }, undefined, 201);
  const actor = (await api('auth/reseller/login', { email, password })).token;
  lic('a', 'active', 'monthly', now + DAY, r.id);
  lic('b', 'active', 'monthly', now + DAY);
  payment('p', { license: 'b' });
  const summary = await api('stats/overview', undefined, actor);
  assert.equal(summary.expiring_7d, 1);
  assert.equal(summary.active_non_trial, 1);
  assert.equal(summary.payments_30d, undefined);
  assert.equal((await api('licenses?status=active', undefined, actor)).total, 1);
  await api('insights', undefined, actor, 403);
  db.exec("UPDATE admin_users SET role='support'");
  const support = await api('stats/overview');
  assert.equal(support.payments_30d, undefined);
  assert.equal(support.revenue_30d_cents, undefined);
});
