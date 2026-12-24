// Contrats owner privés, outbox transactionnelle et diagnostics de fixture.
// Aucun navigateur ni service Push réel n'est inscrit ou appelé.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHmac } from 'node:crypto';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { createD1, fakeRealtimeHub } from './test_support/d1_sqlite.mjs';
import { ensurePanelAlertsSchema, collectConfirmedOrderFailures, panelAlertPayload } from './panel-alerts.js';
import { validatePanelPushEndpoint } from './panel-alerts-api.js';
import { parseConfirmedNovatubeIncidents, collectNovatubeBlackboxIncidents } from './panel-alerts-blackbox.js';

const entry = await import(process.env.PANEL_ALERTS_TEST_ENTRY
  ? pathToFileURL(resolve(process.env.PANEL_ALERTS_TEST_ENTRY)).href : new URL('./novatube4k-entry.js', import.meta.url).href);
const ROOT = '/api/v1/panel-alerts', RAW = 'AABBCCDDEE91', KEY = 'a9'.repeat(32);
const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
const PUBLIC = Buffer.from(await crypto.subtle.exportKey('raw', pair.publicKey)).toString('base64url');
const AUTH = Buffer.alloc(16, 19).toString('base64url');
const PREFS = { enabled: true, types: { new_device: true, activation: true, problem: true } };
const subscription = (n = 1) => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/fixture-' + n,
  keys: { p256dh: PUBLIC, auth: AUTH }, expirationTime: null, label: 'Téléphone fixture', permission: 'granted', consent: true });

async function fixture(t, jitterMs = 0) {
  const { DB, db, faults } = createD1({ jitterMs, extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  const env = { DB, ADMIN_SECRET: crypto.randomUUID(), SECRETS_KEY: crypto.randomUUID(),
    ACCOUNT_ENCRYPTION_KEY: crypto.randomUUID(), DEVICE_TOKEN_SECRET: crypto.randomUUID(),
    DEFAULT_SERVERS: '[]', PANEL_PUSH_PUBLIC_KEY: PUBLIC, PANEL_ORIGINS: 'https://panel.fixture.test' };
  env.RT_HUB = fakeRealtimeHub(env, entry.RealtimeHub);
  const pending = [], outbound = [];
  const ctx = { waitUntil(p) { pending.push(Promise.resolve(p)); }, passThroughOnException() {} };
  t.mock.method(globalThis, 'fetch', async () => { outbound.push(true); return new Response('fixture external denied', { status: 503 }); });
  async function drain() { while (pending.length) await Promise.all(pending.splice(0)); }
  async function api(method, path, { token, body, text, headers = {} } = {}) {
    const h = { 'content-type': 'application/json', 'cf-connecting-ip': '192.0.2.91', ...headers };
    if (token) h.authorization = 'Bearer ' + token;
    const response = await entry.default.fetch(new Request('https://fixture.test' + path, {
      method, headers: h, body: text ?? (body === undefined ? undefined : JSON.stringify(body)),
    }), env, ctx);
    const raw = await response.text(); let json;
    try { json = JSON.parse(raw); } catch { json = null; }
    await drain(); return { status: response.status, json, raw, headers: response.headers };
  }
  async function login(email = 'admin') {
    const r = await api('POST', '/api/v1/auth/login', { body: { email, password: env.ADMIN_SECRET } });
    assert.equal(r.status, 200); return r.json.token;
  }
  const token = await login();
  const claims = JSON.parse(Buffer.from(token.split('.')[1], 'base64url'));
  async function secondOwner() {
    const id = 'adm_fixture_second', email = 'second@example.test';
    db.prepare(`INSERT INTO admin_users(id,email,password_hash,name,role,is_active,created_at)
      SELECT ?,?,password_hash,'Fixture2','super_admin',1,? FROM admin_users WHERE id=?`)
      .run(id, email, Date.now(), claims.sub);
    return { id, token: await login(email) };
  }
  async function device(action = 'register', body = {}, key = KEY) {
    return api('POST', '/api/novatube4k/' + action, { body: { raw_mac: RAW, ...body }, headers: { 'X-Device-Key': key } });
  }
  async function register() { const r = await device(); assert.equal(r.status, 200); return r.json.mac; }
  async function prefs(value = PREFS, useToken = token) {
    return api('PUT', ROOT + '/preferences', { token: useToken, body: value });
  }
  function subscribe(body = subscription(), useToken = token) {
    return api('POST', ROOT + '/subscriptions', { token: useToken, body });
  }
  function events() { return db.prepare('SELECT * FROM panel_alert_events ORDER BY seq').all().map((r) => ({ ...r })); }
  await ensurePanelAlertsSchema(env);
  t.after(async () => { await drain(); assert.deepEqual(outbound, [], 'aucun envoi Push ou fournisseur'); db.close(); });
  return { env, DB, db, faults, api, token, claims, login, secondOwner, device, register, prefs, subscribe, events };
}

test('endpoints Push bornés : seulement services connus, aucun SSRF ni redirect fourni', () => {
  for (const url of ['https://fcm.googleapis.com/fcm/send/token:fixture', 'https://fcm.googleapis.com/wp/token',
    'https://updates.push.services.mozilla.com/wpush/v2/token', 'https://web.push.apple.com/Qfixture']) assert.equal(validatePanelPushEndpoint(url), true);
  for (const url of ['http://fcm.googleapis.com/fcm/send/token', 'https://localhost/fcm/send/token',
    'https://127.0.0.1/fcm/send/token', 'https://fcm.googleapis.com.evil.test/fcm/send/token',
    'https://user:pass@fcm.googleapis.com/fcm/send/token', 'https://fcm.googleapis.com:8443/fcm/send/token',
    'https://fcm.googleapis.com/fcm/send/token?redirect=https://evil.test', 'https://fcm.googleapis.com/fcm/send/token#secret',
    'https://fcm.googleapis.com/anything', 'https://notify.windows.com/w/?token=unverified']) assert.equal(validatePanelPushEndpoint(url), false);
});

test('préférences désactivées par défaut, clé publique seule et session réelle obligatoire', async (t) => {
  const f = await fixture(t);
  const r = await f.api('GET', ROOT + '/preferences', { token: f.token });
  assert.equal(r.status, 200); assert.equal(r.json.enabled, false); assert.deepEqual(r.json.types, PREFS.types);
  assert.equal(r.json.public_key, PUBLIC); assert.equal(r.json.push_available, true);
  const noSid = { ...f.claims }; delete noSid.sid;
  const input = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url') + '.' + Buffer.from(JSON.stringify(noSid)).toString('base64url');
  const legacy = input + '.' + createHmac('sha256', f.env.ADMIN_SECRET).update(input).digest('base64url');
  assert.equal((await f.api('GET', '/api/v1/auth/me', { token: legacy })).status, 200);
  assert.equal((await f.api('GET', ROOT + '/preferences', { token: legacy })).json.error, 'session_required');
  delete f.env.PANEL_PUSH_PUBLIC_KEY;
  const missing = await f.api('GET', ROOT + '/preferences', { token: f.token });
  assert.equal(missing.json.push_available, false); assert.equal(missing.json.public_key, null);
});

test('auth historique, origine, rôle courant et révocation de session protègent toutes les routes', async (t) => {
  const f = await fixture(t);
  for (const path of ['/preferences','/events','/subscriptions']) {
    assert.equal((await f.api('GET', ROOT + path)).status, 401);
    assert.equal((await f.api('GET', ROOT + path, { token: f.token, headers: { Origin: 'https://evil.test' } })).status, 403);
  }
  for (const role of ['admin', 'support']) {
    f.db.prepare('UPDATE admin_users SET role=? WHERE id=?').run(role, f.claims.sub);
    assert.equal((await f.api('GET', ROOT + '/events', { token: f.token })).status, 403);
    assert.equal((await f.subscribe()).status, 403);
  }
  f.db.prepare("UPDATE admin_users SET role='super_admin' WHERE id=?").run(f.claims.sub);
  f.db.prepare('DELETE FROM auth_sessions WHERE id=?').run(f.claims.sid);
  assert.equal((await f.api('GET', ROOT + '/events', { token: f.token })).status, 401);
});

test('consentement compte et navigateur explicite, clés sur courbe et expiration de session', async (t) => {
  const f = await fixture(t);
  assert.equal((await f.subscribe()).json.error, 'consent_required');
  assert.equal((await f.prefs()).status, 200);
  for (const body of [{ ...subscription(), consent: false }, { ...subscription(), permission: 'denied' }]) {
    assert.equal((await f.subscribe(body)).json.error, 'consent_required');
  }
  const badPoint = Buffer.concat([Buffer.from([4]), Buffer.alloc(64)]).toString('base64url');
  for (const body of [{ ...subscription(), keys: { auth: AUTH, p256dh: badPoint } },
    { ...subscription(), keys: { auth: 'bad', p256dh: PUBLIC } }, { ...subscription(), expirationTime: Date.now() - 1 }]) {
    assert.equal((await f.subscribe(body)).json.error, 'invalid_subscription');
  }
  const r = await f.subscribe(); assert.equal(r.status, 201); assert.equal(r.json.delivery_confirmed, false);
  assert.equal(r.json.expires_at, f.db.prepare('SELECT expires_at FROM auth_sessions WHERE id=?').get(f.claims.sid).expires_at);
  assert.ok(r.json.consented_at > 0);
});

test('liste des abonnements et audit ne révèlent endpoint, auth, p256dh ou session_id', async (t) => {
  const f = await fixture(t); await f.prefs(); const made = await f.subscribe();
  const listed = await f.api('GET', ROOT + '/subscriptions', { token: f.token });
  assert.equal(listed.status, 200); assert.equal(listed.json.items[0].id, made.json.id);
  assert.equal(listed.json.items[0].current_session, true);
  const audit = JSON.stringify(f.db.prepare("SELECT after_json FROM audit_logs WHERE action='panel.push.subscribe'").all());
  for (const secret of [subscription().endpoint, AUTH, PUBLIC, f.claims.sid]) {
    assert.ok(!listed.raw.includes(secret)); assert.ok(!audit.includes(secret));
  }
});

test('souscriptions concurrentes même endpoint retrouvent un ID réel ; plafond atomique de cinq', async (t) => {
  const f = await fixture(t, 2); await f.prefs();
  const twins = await Promise.all([f.subscribe(), f.subscribe()]);
  assert.equal(new Set(twins.map((r) => r.json.id)).size, 1);
  assert.equal(f.db.prepare('SELECT COUNT(*) n FROM panel_push_subscriptions').get().n, 1);
  const extra = await Promise.all(Array.from({ length: 6 }, (_, n) => f.subscribe(subscription(n + 2))));
  assert.equal(extra.filter((r) => r.status < 300).length, 4);
  assert.equal(extra.filter((r) => r.status === 409).length, 2);
  assert.equal(f.db.prepare('SELECT COUNT(*) n FROM panel_push_subscriptions WHERE enabled=1').get().n, 5);
});

test('aucune prise de souscription d’un autre owner, lectures propres et révocation idempotente', async (t) => {
  const f = await fixture(t); await f.prefs(); const sub = await f.subscribe(); const second = await f.secondOwner();
  await f.prefs(PREFS, second.token);
  assert.equal((await f.subscribe(subscription(), second.token)).json.error, 'subscription_conflict');
  assert.deepEqual((await f.api('GET', ROOT + '/subscriptions', { token: second.token })).json.items, []);
  assert.equal((await f.api('DELETE', ROOT + '/subscriptions/' + sub.json.id, { token: second.token })).status, 404);
  assert.equal((await f.api('DELETE', ROOT + '/subscriptions/' + sub.json.id, { token: f.token })).status, 200);
  assert.equal((await f.api('DELETE', ROOT + '/subscriptions/' + sub.json.id, { token: f.token })).status, 200);
  assert.equal(f.db.prepare('SELECT enabled FROM panel_push_subscriptions').get().enabled, 0);
});

test('échec audit opt-in : souscription non engagée, aucun faux succès', async (t) => {
  const f = await fixture(t); await f.prefs();
  f.faults.add({ match: /INSERT INTO audit_logs[\s\S]*panel\.push\.subscribe/, times: 1, when: 'after' });
  assert.equal((await f.subscribe()).status, 503);
  assert.equal(f.db.prepare('SELECT COUNT(*) n FROM panel_push_subscriptions').get().n, 0);
});

test('réactivation d’une catégorie relève enabled_at et corps incomplets rejetés sans journal privé', async (t) => {
  const f = await fixture(t); await f.prefs({ enabled: true, types: { ...PREFS.types, problem: false } });
  f.db.prepare('UPDATE panel_alert_preferences SET enabled_at=1').run();
  assert.equal((await f.prefs()).status, 200);
  assert.ok(f.db.prepare('SELECT enabled_at FROM panel_alert_preferences').get().enabled_at > 1);
  for (const value of [{ enabled: true }, { ...PREFS, types: { ...PREFS.types, secret: 'must-not-store' } },
    { ...PREFS, types: { ...PREFS.types, problem: 1 } }]) assert.equal((await f.prefs(value)).status, 400);
  assert.equal((await f.api('PUT', ROOT + '/preferences', { token: f.token, text: 'x'.repeat(8193) })).status, 413);
  assert.ok(!JSON.stringify(f.db.prepare('SELECT * FROM audit_logs').all()).includes('must-not-store'));
});

test('nouvel essai : nouvelle box et licence activée distinctes, une seule fois sans paiement', async (t) => {
  const f = await fixture(t, 2);
  const first = await Promise.all([f.device(), f.device()]);
  assert.ok(first.every((r) => r.status === 200));
  assert.equal(first.filter((r) => r.json.created).length, 1);
  const mac = first[0].json.mac;
  assert.equal(first[0].json.plan, 'trial10');
  assert.equal(first[0].json.trial.expires_at - first[0].json.trial.started_at, 10 * 86400000);
  const events = f.events();
  assert.equal(events.length, 2);
  assert.deepEqual(events.map((r) => r.type), ['new_device', 'activation']);
  assert.deepEqual(events.map((r) => r.source_kind), ['devices', 'licenses']);
  assert.equal(new Set(events.map((r) => r.event_id)).size, 2);
  assert.equal(new Set(events.map((r) => r.dedupe_key)).size, 2);
  assert.equal(events[1].title, 'Licence activée');
  assert.doesNotMatch(events.map((r) => r.title + ' ' + r.message).join('\n'), /paiement|payé|facturé|payment|paid|EUR|€/i);
  assert.ok(events.every((r) => r.mac === mac && r.url === '/devices?mac=' + mac));
  await f.register(); await f.device('state');
  assert.deepEqual(f.events(), events, 'register et poll ne répètent aucune des deux alertes');
  assert.equal(f.db.prepare('SELECT COUNT(*) n FROM credit_ledger').get().n, 0);
  assert.equal(f.db.prepare('SELECT COUNT(*) n FROM payments').get().n, 0);
  assert.ok(!JSON.stringify(events).includes(RAW)); assert.ok(!JSON.stringify(events).includes(KEY));
});

test('échec du premier enrôlement après les triggers : aucune box, licence, ancre ou alerte engagée', async (t) => {
  const f = await fixture(t);
  f.faults.add({ match: /INSERT INTO novatube4k_devices/, times: 1, when: 'after' });
  assert.equal((await f.device()).status, 503);
  for (const table of ['devices', 'licenses', 'novatube4k_devices', 'novatube4k_trial_entitlements', 'credit_ledger', 'payments']) {
    assert.equal(f.db.prepare('SELECT COUNT(*) n FROM ' + table).get().n, 0, table);
  }
  assert.deepEqual(f.events(), []);
  const retry = await f.device(); assert.equal(retry.status, 200); assert.equal(retry.json.created, true);
  assert.equal(retry.json.plan, 'trial10');
  assert.deepEqual(f.events().map((r) => r.type), ['new_device', 'activation']);
  await f.register();
  assert.equal(f.events().length, 2);
});

test('activation engagée avec ou sans Idempotency-Key, renouvellement, no-op lifetime dédupliqué', async (t) => {
  const f = await fixture(t), mac = await f.register();
  const trialEvents = f.events().filter((r) => r.type === 'activation').length;
  assert.equal(trialEvents, 1, 'une activation réelle de la licence gratuite précède les achats');
  const body = { mac, plan: 'yearly' }, headers = { 'Idempotency-Key': 'fixture-owner-alert-idem-001' };
  assert.equal((await f.api('POST', '/api/v1/activate', { token: f.token, body, headers })).status, 201);
  assert.equal((await f.api('POST', '/api/v1/activate', { token: f.token, body, headers })).status, 201);
  assert.equal(f.events().filter((r) => r.type === 'activation').length, trialEvents + 1);
  assert.equal((await f.api('POST', '/api/v1/activate', { token: f.token, body })).status, 201);
  assert.equal(f.events().filter((r) => r.type === 'activation').length, trialEvents + 2);
  const id = f.db.prepare('SELECT id FROM licenses').get().id;
  assert.equal((await f.api('POST', '/api/v1/licenses/' + id + '/renew', { token: f.token, body: { plan: 'yearly' } })).status, 200);
  assert.equal(f.events().filter((r) => r.type === 'activation').length, trialEvents + 3);
  assert.equal((await f.api('POST', '/api/v1/activate', { token: f.token, body: { mac, plan: 'lifetime' } })).status, 201);
  assert.equal((await f.api('POST', '/api/v1/activate', { token: f.token, body: { mac, plan: 'lifetime' } })).status, 200);
  assert.equal(f.events().filter((r) => r.type === 'activation').length, trialEvents + 4);
});

test('rollback de transaction annule aussi l’alerte et SQL changes() garde sa sémantique', async (t) => {
  const f = await fixture(t), mac = await f.register();
  const licence = f.db.prepare('SELECT * FROM licenses').get();
  const events = f.events(), until = licence.expires_at + 5000;
  const updated = Math.max(Date.now(), licence.updated_at + 1);
  await assert.rejects(f.DB.batch([
    f.DB.prepare("UPDATE licenses SET status='active',expires_at=?,updated_at=? WHERE id=?").bind(until, updated, licence.id),
    f.DB.prepare('INSERT INTO fixture_missing_table VALUES(1)'),
  ]));
  assert.deepEqual(f.db.prepare('SELECT * FROM licenses').get(), licence);
  assert.deepEqual(f.events(), events);
  const result = await f.DB.batch([
    f.DB.prepare("UPDATE licenses SET status='active',expires_at=?,updated_at=? WHERE id=?").bind(until, updated, licence.id),
    f.DB.prepare('SELECT changes() n'),
  ]);
  assert.equal(result[1].results[0].n, 1); assert.equal(f.events().filter((r) => r.type === 'activation').length, 2);
  assert.equal(f.events()[0].mac, mac);
});

test('inbox durable paginée et lecture propre à chaque owner', async (t) => {
  const f = await fixture(t); await f.register(); const second = await f.secondOwner();
  const first = await f.api('GET', ROOT + '/events', { token: f.token });
  assert.equal(first.json.items.length, 2); assert.equal(first.json.unread_count, 2);
  const id = first.json.items[0].event_id;
  assert.equal((await f.api('POST', ROOT + '/read', { token: f.token, body: { event_ids: [id,id] } })).json.updated, 1);
  assert.equal((await f.api('GET', ROOT + '/events?after=' + first.json.next_cursor, { token: f.token })).json.items.length, 0);
  assert.equal((await f.api('GET', ROOT + '/events', { token: f.token })).json.unread_count, 1);
  assert.equal((await f.api('POST', ROOT + '/read', { token: f.token, body: { event_ids: [first.json.items[1].event_id] } })).json.updated, 1);
  assert.equal((await f.api('GET', ROOT + '/events', { token: f.token })).json.unread_count, 0);
  assert.equal((await f.api('GET', ROOT + '/events', { token: second.token })).json.unread_count, 2);
  assert.equal((await f.api('GET', ROOT + '/events?after=-1', { token: f.token })).status, 400);
});

test('demande recovery récente dédupliquée, aucun code/hash/MAC brute dans l’alerte', async (t) => {
  const f = await fixture(t), mac = await f.register();
  // Création du schéma recovery comme dans un déploiement coordonné, puis
  // nouveau DB binding pour réévaluer les tables optionnelles sans délai.
  await f.device('register', {}, 'b8'.repeat(32));
  await ensurePanelAlertsSchema({ DB: { prepare: f.DB.prepare, batch: f.DB.batch } });
  f.db.prepare('DELETE FROM panel_alert_events WHERE type=\'problem\'').run();
  const a = await f.device('register', {}, 'c7'.repeat(32));
  const b = await f.device('register', {}, 'd6'.repeat(32));
  assert.equal(a.status, 409); assert.equal(b.status, 409);
  const problems = f.events().filter((r) => r.type === 'problem'); assert.equal(problems.length, 1);
  const text = JSON.stringify(problems);
  assert.ok(text.includes(mac));
  for (const secret of [RAW, KEY, a.json.recovery.code, b.json.recovery.code]) assert.ok(!text.includes(secret));
});

test('scan ACK borné, échec persisté unique ; ni expired ni absence de poll ni ancien incident', async (t) => {
  const f = await fixture(t), mac = await f.register(); await f.device('panel');
  const now = Date.now(), started = f.db.prepare('SELECT installed_at FROM panel_alert_meta').get().installed_at;
  for (const [id,state,time] of [['ord_fixture_failed','failed',now],['ord_fixture_expired','expired',now],['ord_fixture_old','failed',started-1]]) {
    f.db.prepare(`INSERT INTO box_orders(order_id,mac,kind,state,created_at,updated_at,failed_srv)
      VALUES(?,?,'restart',?,?,?,?)`).run(id,mac,state,now,now,time);
  }
  assert.equal((await collectConfirmedOrderFailures(f.env, now)).inserted, 1);
  assert.equal((await collectConfirmedOrderFailures(f.env, now)).inserted, 0);
  assert.equal(f.events().filter((r) => r.type === 'problem').length, 1);
});

function journal(mac, lines) { return 'NovaTube — journal de la box\nMAC Atlas : ' + mac + '\nÉvénements récents (UTC) :\n' + lines.join('\n') + '\n'; }
function stamp(time) { return new Date(time).toISOString().slice(0,19).replace('T',' '); }

test('parseur incidents strict : erreurs récentes fixes, succès ultérieur, horloge et journal ancien', () => {
  const now = Date.now(), mac = 'MK:11:22:33:44:55', line = (offset, code) => stamp(now + offset) + '  ' + code;
  const data = journal(mac, [line(-2000,'provider.http_auth'),line(-1000,'source.import_format')]);
  assert.equal(parseConfirmedNovatubeIncidents(data,mac,now).length,2);
  for (const text of [journal(mac,[line(-700000,'provider.http_auth')]),journal(mac,[line(70000,'provider.http_auth')]),
    journal(mac,[line(-1000,'source.import_cancelled')]),journal(mac,[line(-1000,'network.offline')]),
    journal(mac,[line(-1000,'player.state_2')]),journal(mac,[line(-1000,'provider.http_auth') + ' https://private.test']),
    journal(mac,[line(-2000,'provider.http_auth'),line(-1000,'xtream.authenticated')]),
    journal(mac,['2026-02-31 12:00:00  provider.http_auth'])]) assert.deepEqual(parseConfirmedNovatubeIncidents(text,mac,now),[]);
  assert.deepEqual(parseConfirmedNovatubeIncidents(data,'MK:11:22:33:44:56',now),[]);
});

test('journal authentifié enregistré : incident expurgé unique, mauvaise clé ou texte libre sans alerte', async (t) => {
  const f = await fixture(t), mac = await f.register(), now = Date.now();
  const text = journal(mac, [stamp(now-1000)+'  provider.reply_refused']);
  assert.equal((await f.device('blackbox', { text }, 'ff'.repeat(32))).status,401);
  assert.equal(f.events().filter((r)=>r.type==='problem').length,0);
  assert.equal((await f.device('blackbox', { text })).status,200);
  assert.equal((await f.device('blackbox', { text })).status,200);
  const events = f.events().filter((r)=>r.type==='problem'); assert.equal(events.length,1);
  assert.equal(events[0].url,'/blackbox?mac='+mac);
  assert.ok(!JSON.stringify(events).includes(RAW)); assert.ok(!JSON.stringify(events).includes('provider.reply_refused\n'));
  assert.equal((await f.device('blackbox', { text:'Connexion hors ligne, aucune preuve d’échec.' })).status,200);
  assert.equal(f.events().filter((r)=>r.type==='problem').length,1);
});

test('payload Push uniquement borné et liens internes, aucune URL fournisseur', () => {
  const valid = {event_id:'pae_fixture_1234',type:'problem',title:'Échec',message:'Échec signalé par la box.',url:'/blackbox?mac=MK:11:22:33:44:55'};
  assert.deepEqual(panelAlertPayload(valid),{v:1,...valid});
  for(const patch of [{url:'https://evil.test/devices?mac=MK:11:22:33:44:55'},
    {url:'/devices?mac=MK:11:22:33:44:55&token=secret'},{message:'https://private.test/u/p'},
    {title:'x'.repeat(97)},{event_id:'bad'},{url:'/devices?mac=MK:11:22:33:44:55#secret'}]) assert.equal(panelAlertPayload({...valid,...patch}),null);
});

function incidentFixture(f, n, { mac = 'MK:01:02:03:04:05', app = 'app_fixture', kind = 'recovery',
  cause = 'fixture_hidden', time = Date.now(), type = 'problem' } = {}) {
  const id = 'pae_test_' + n;
  f.db.prepare(`INSERT INTO panel_alert_events
    (event_id,dedupe_key,type,mac,app_id,created_at,title,message,url,source_kind,source_id)
    VALUES(?,?,?,?,?,?,'Événement','Détection',?,?,?)`)
    .run(id, id, type, mac, app, time, '/devices?mac=' + mac, kind, cause);
  return id;
}

test('100 occurrences, une seule fiche, historique complet et lecture bornée par propriétaire', async t => {
  const f = await fixture(t), second = await f.secondOwner();
  const url = ROOT + '/events?view=incidents';
  const get = async (tail = '', token = f.token) => (await f.api('GET', url + tail, { token })).json;
  assert.equal((await get()).unread_incidents, 0);
  for (let i=0; i<100; i++) incidentFixture(f, i, { cause: 'fixture_hidden_' + i });
  const result = await get();
  assert.equal(result.items.length,1);
  assert.equal(result.unread_count,100);
  assert.equal(result.unread_incidents,1);
  const issue = result.items[0];
  assert.equal(issue.occurrences,100); assert.equal(issue.priority,'P1');
  assert.equal(issue.scope, 'individual'); assert.equal(issue.unread,100);
  assert.doesNotMatch(JSON.stringify(result),/fixture_hidden|source_id|dedupe_key/);
  const incident = issue.event_id;
  const historyUrl = ROOT + '/events?view=history&incident=' + incident;
  const first = (await f.api('GET',historyUrl,{token:f.token})).json;
  const secondPage = (await f.api('GET',historyUrl+'&before='+first.next_before,{token:f.token})).json;
  assert.equal(new Set([...first.items,...secondPage.items].map(x => x.event_id)).size,100);
  assert.equal(secondPage.next_before,null);
  incidentFixture(f,100);
  const read = () => f.api('POST', ROOT+'/read',{ token: f.token, body: { incident } });
  assert.equal((await read()).json.updated,100); assert.equal((await read()).json.updated,0);
  assert.equal((await get()).unread_count,1);
  assert.equal((await get()).items[0].read_at,null);
  assert.equal((await get('',second.token)).unread_count,101);
  assert.equal((await get('&through='+result.next_cursor)).items[0].occurrences,100);
  assert.equal(f.events().length,101);
  assert.equal((await f.api('GET',ROOT+'/events',{token:f.token})).json.items.length,50);
});

test('corrélation récente par application, appareil et cause sans fusion des licences', async t => {
  const f = await fixture(t);
  const read = async (tail = '') => (await f.api('GET',ROOT+'/events?view=incidents'+tail,{token:f.token})).json;
  const kind='novatube_blackbox';
  incidentFixture(f,'past',{kind,time:Date.now()-620000});
  for (let i=10;i<20;i++) incidentFixture(f,i,{kind, mac:'MK:01:02:03:04:'+i});
  incidentFixture(f,21,{kind,app:'another'});
  incidentFixture(f,22,{kind,cause:'other'});
  for (const id of [23,24]) incidentFixture(f,id,{kind:'licenses',type:'activation'});
  const data = await read();
  assert.equal(data.items.length,15);
  assert.equal(data.items.filter(x=>x.priority==='P0' && x.scope==='collective' && x.recent_devices===10).length,10);
  assert.equal(data.items.filter(x=>x.priority==='P2').length,3);
  assert.equal(data.items.filter(x=>x.priority==='P3').length,2);
  const page = await read('&limit=3');
  const next = await read('&before='+page.next_before);
  assert.equal(next.items.length,12); assert.equal(next.next_before,null);
  assert.equal(next.unread_count,15); assert.equal(next.unread_incidents,15);
});

test('vue privée, curseurs stricts et échec de lecture sans faux succès', async t => {
  const f = await fixture(t);
  const incident = incidentFixture(f,1);
  const url = ROOT+'/events?view=incidents';
  assert.equal((await f.api('GET',url)).status,401);
  for(const suffix of ['&before=0','&through=1.1','&after=5','&before=-2','&limit=101']) {
    assert.equal((await f.api('GET',url+suffix,{token:f.token})).status,400);
  }
  for(const body of [{incident,event_ids:[incident]},{incident:'!'}]) {
    assert.equal((await f.api('POST',ROOT+'/read',{token:f.token,body})).status,400);
  }
  f.faults.add({ match:/INSERT INTO panel_alert_reads/ });
  assert.equal((await f.api('POST',ROOT+'/read',{token:f.token,body:{incident}})).status,503);
  assert.equal((await f.api('GET',url,{token:f.token})).json.unread_count,1);
});
