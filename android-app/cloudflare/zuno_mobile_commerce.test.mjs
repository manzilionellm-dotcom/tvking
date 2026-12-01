import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac, generateKeyPairSync } from 'node:crypto';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
const { default: worker } = await import(process.env.ZUNO_COMMERCE_WORKER_ENTRY || './worker.js');
import { PRODUCT_ID, commerceBody, ownsLifetime, parseRegionPrice } from './zuno_mobile_commerce.js';

const packageName = 'com.sevenmotion.tv.seven_tv';
const bought = { purchaseStateContext: { purchaseState: 'PURCHASED' }, productLineItem: [{
  productId: PRODUCT_ID, productOfferDetails: { consumptionState: 'CONSUMPTION_STATE_YET_TO_BE_CONSUMED', refundableQuantity: 1 },
}] };

test('Le reçu doit rester acheté, non consommé, non remboursé et du bon produit', () => {
  assert.equal(ownsLifetime(bought), true);
  for (const state of ['PENDING', 'CANCELLED', '']) assert.equal(ownsLifetime({ ...bought, purchaseStateContext: { purchaseState: state } }), false);
  for (const update of [{ productId: 'unrelated' }, { productOfferDetails: { ...bought.productLineItem[0].productOfferDetails, rentOfferDetails: {} } },
    { productOfferDetails: { ...bought.productLineItem[0].productOfferDetails, refundableQuantity: 0 } },
    { productOfferDetails: { ...bought.productLineItem[0].productOfferDetails, consumptionState: 'CONSUMPTION_STATE_CONSUMED' } }]) {
    assert.equal(ownsLifetime({ ...bought, productLineItem: [{ ...bought.productLineItem[0], ...update }] }), false);
  }
  assert.equal(ownsLifetime(null), false);
});

test('Le prix régional garde ses décimales et exige une devise, un pays et un montant positif', () => {
  const price = { region: 'SE', currency: 'SEK', amount: '19.09' };
  assert.deepEqual(parseRegionPrice(price).price, { currencyCode: 'SEK', units: '19', nanos: 90000000 });
  for (const amount of ['-1', '0.00', '3,7', '-0.5', '1e5', {}, []]) assert.throws(() => parseRegionPrice({ ...price, amount }));
  for (const region of ['SEK', '42']) assert.throws(() => parseRegionPrice({ ...price, region }));
});

test('Les requêtes JSON hors limite sont rejetées sans considérer Content-Length', async () => {
  const req = new Request('https://local.test', { method: 'POST', body: ' '.repeat(8200) });
  await assert.rejects(commerceBody(req), { status: 413 });
});

function envForTest() {
  const sqlite = new DatabaseSync(':memory:');
  sqlite.exec(readFileSync(new URL('./schema.sql', import.meta.url), 'utf8'));
  sqlite.exec(`INSERT INTO admin_users(id,email,password_hash,role,created_at) VALUES
    ('super_admin','owner@example.test','test','super_admin',1),('admin','admin@example.test','test','admin',1);
    ALTER TABLE resellers ADD COLUMN level TEXT;
    ALTER TABLE resellers ADD COLUMN permissions TEXT;
    INSERT INTO resellers(id,email,password_hash,created_at) VALUES('reseller','staff@example.test','test',1);`);
  const DB = { batch: statements => statements.map(statement => statement.run()), prepare(sql) {
    function bind(...args) { return { run: () => ({ meta: { changes: sqlite.prepare(sql).run(...args).changes } }), first: () => sqlite.prepare(sql).get(...args), all: () => ({ results: sqlite.prepare(sql).all(...args) }) }; }
    return { ...bind(), bind };
  } };
  const { privateKey } = generateKeyPairSync('rsa', { modulusLength: 2048, privateKeyEncoding: { type: 'pkcs8', format: 'pem' }, publicKeyEncoding: { type: 'spki', format: 'pem' } });
  return { DB, ADMIN_SECRET: 'unit-test-secret-zuno-commerce',
    ZUNO_GOOGLE_PLAY_SERVICE_ACCOUNT: JSON.stringify({ client_email: 'fixture@example.test', private_key: privateKey }) };
}
function token(secret, role) {
  const parts = [{ typ: 'JWT', alg: 'HS256' }, { sub: role, role, iat: Math.floor(Date.now() / 1000), exp: Math.floor(Date.now() / 1000) + 1000 }];
  const payload = parts.map(v => Buffer.from(JSON.stringify(v)).toString('base64url')).join('.');
  return payload + '.' + createHmac('sha256', secret).update(payload).digest('base64url');
}

test('Au travers du routeur, seul le propriétaire prépare le prix et bascule le mode, un ancien reçu reste valide', async t => {
  const env = envForTest();
  let product = null, getReceipt = true;
  const base = 'https://androidpublisher.googleapis.com/androidpublisher/v3/applications/' + packageName;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (url === 'https://oauth2.googleapis.com/token') return Response.json({ access_token: 'mock-publisher' });
    assert.equal(options.headers.Authorization, 'Bearer mock-publisher');
    if (url === base + '/oneTimeProducts/' + PRODUCT_ID && options.method === 'GET') return Response.json(product, { status: product ? 200 : 404 });
    if (url === base + '/pricing:convertRegionPrices') return Response.json({ convertedRegionPrices: { SE: { price: { currencyCode: 'SEK' } }, FR: { price: { currencyCode: 'EUR' } } }, regionVersion: { version: '2026/01' } });
    if (url.startsWith(base + '/onetimeproducts/' + PRODUCT_ID + '?') && options.method === 'PATCH') {
      const request = JSON.parse(options.body);
      const state = product?.purchaseOptions[0].state || 'DRAFT';
      product = { ...product, ...request, regionsVersion: { version: '2026/01' } };
      product.purchaseOptions[0].state = state;
      return Response.json(product);
    }
    if (url === base + '/oneTimeProducts/' + PRODUCT_ID + '/purchaseOptions:batchUpdateStates') {
      assert.equal(JSON.parse(options.body).requests[0].activatePurchaseOptionRequest.productId, PRODUCT_ID);
      product.purchaseOptions[0].state = 'ACTIVE'; return Response.json({ oneTimeProducts: [product] });
    }
    if (url === base + '/purchases/productsv2/tokens/fixture-token') return Response.json(getReceipt ? bought : {}, { status: getReceipt ? 200 : 410 });
    throw new Error('Endpoint Google inattendu');
  });
  async function send(path, method = 'GET', body, role) {
    const headers = { 'content-type': 'application/json' };
    if (role) headers.Authorization = 'Bearer ' + token(env.ADMIN_SECRET, role);
    return worker.fetch(new Request('https://local.test/api/' + path, { method, headers, body: JSON.stringify(body) }), env, {});
  }
  const path = 'zuno-mobile/commerce', prices = 'v1/zuno-mobile/prices', config = 'v1/' + path;
  assert.deepEqual(await (await send(path)).json(), { mode: 'free', productId: PRODUCT_ID });
  assert.equal((await send(config, 'PUT', { mode: 'paid' })).status, 401);
  for (const role of ['admin','reseller']) assert.equal((await send(prices, 'PUT', {}, role)).status, 403);
  assert.equal((await send(config, 'PUT', { mode: 'paid' }, 'super_admin')).status, 409);
  const price = { region: 'SE', currency: 'SEK', amount: '19.50' };
  assert.equal((await send(prices, 'PUT', { ...price, currency: 'EUR' }, 'super_admin')).status, 400);
  assert.equal((await send(prices, 'PUT', price, 'super_admin')).status, 200);
  assert.equal((await (await send(path)).json()).mode, 'free');
  assert.equal((await send(prices, 'PUT', { region: 'FR', currency: 'EUR', amount: '2.00' }, 'super_admin')).status, 200);
  assert.equal(product.purchaseOptions[0].regionalPricingAndAvailabilityConfigs.length, 2);
  assert.equal((await send(config, 'PUT', { mode: 'paid' }, 'super_admin')).status, 200);
  assert.equal((await (await send(path)).json()).mode, 'paid');
  assert.equal(product.purchaseOptions[0].state, 'ACTIVE');
  const receipt = { purchaseToken: 'fixture-token', productId: PRODUCT_ID };
  assert.deepEqual(await (await send('zuno-mobile/play-purchase', 'POST', receipt)).json(), { entitled: true });
  assert.equal((await send(prices, 'PUT', { ...price, amount: '49' }, 'super_admin')).status, 200);
  assert.deepEqual(await (await send('zuno-mobile/play-purchase', 'POST', receipt)).json(), { entitled: true });
  getReceipt = false;
  assert.deepEqual(await (await send('zuno-mobile/play-purchase', 'POST', receipt)).json(), { entitled: false });
  delete env.ZUNO_GOOGLE_PLAY_SERVICE_ACCOUNT;
  assert.equal((await send(config, 'PUT', { mode: 'free' }, 'super_admin')).status, 200);
  assert.equal((await (await send(path)).json()).mode, 'free');
  assert.equal((await send(config, 'PUT', { mode: 'paid' }, 'super_admin')).status, 503);
});
