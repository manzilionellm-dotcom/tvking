import test from 'node:test';
import assert from 'node:assert/strict';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { handleNovatubePanelAdmin } from './novatube4k-panel-admin.js';

const mac = 'MK:00:00:00:00:01';
const user = { role: 'super_admin', sid: 'fixture', sub: 'test' };
const now = Date.now();
function setup(t) {
  const { db, DB } = createD1({ schema: false });
  t.after(() => db.close());
  db.exec(`
    CREATE TABLE devices(id TEXT PRIMARY KEY, mac TEXT UNIQUE, customer_id TEXT,last_seen_at INTEGER,device_model TEXT,android_release TEXT,app_version TEXT,block_status TEXT);
    CREATE TABLE licenses(device_id TEXT,app_id TEXT,status TEXT,plan TEXT,expires_at INTEGER);
    CREATE TABLE box_orders(order_id TEXT PRIMARY KEY,mac TEXT,trace_id TEXT,kind TEXT,state TEXT,created_at INTEGER,received_srv INTEGER,applied_srv INTEGER,failed_srv INTEGER,config_rev INTEGER);
    CREATE TABLE rate_limits(k TEXT PRIMARY KEY,count INTEGER,window_start INTEGER);
    CREATE TABLE emotiontv_devices(device_id TEXT PRIMARY KEY,mac TEXT,device_key_hash TEXT,dvr_enabled INTEGER);
    CREATE TABLE emotiontv_pairings(tag TEXT PRIMARY KEY,device_id TEXT,mac TEXT,key_hash TEXT,used_at INTEGER,expires_at INTEGER);
    CREATE TABLE emotiontv_pilot_reports(member TEXT,received INTEGER,starts INTEGER,first_frames INTEGER,startup_ms INTEGER,zaps INTEGER,zap_frames INTEGER,zap_ms INTEGER,stalls INTEGER,failures INTEGER,network INTEGER,retries INTEGER,recovered INTEGER);
    CREATE TABLE device_sources(mac TEXT,type TEXT,updated_at INTEGER,password TEXT);
    CREATE TABLE panel_alert_events(mac TEXT,created_at INTEGER,source_kind TEXT,type TEXT);
    INSERT INTO devices VALUES('dev','${mac}','cust_1',${now - 10000},'Box 1','12','2.3',NULL);
    INSERT INTO licenses VALUES('dev','app_emotiontv','active','trial7',${now - 1000});
    INSERT INTO box_orders VALUES('ord_11111111','${mac}','trace_1','source','sent',${now - 700000},NULL,NULL,NULL,12);
    INSERT INTO device_sources VALUES('${mac}','xtream',${now},'never-export');
    INSERT INTO emotiontv_devices VALUES('dev','${mac}','never-export',1);
  `);
  const env = { DB, EMOTIONTV_SOURCE_KEY: crypto.randomUUID() };
  const lookup = (query, actor = user) =>
    handleNovatubePanelAdmin(
      new Request('https://unit.invalid/api/v1/diagnostic', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query }),
      }),
      env,
      {},
      {
        fetch: async (req) => {
          assert.equal(new URL(req.url).pathname, '/api/v1/auth/me');
          return Response.json({ user: actor });
        },
      },
    );
  return { db, lookup, env };
}

test('propriétaire avec session obligatoire, refus avant lecture et limitation atomique', async (t) => {
  const { lookup, db } = setup(t);
  for (const role of ['admin', 'reseller', 'support'])
    assert.equal((await lookup(mac, { ...user, role })).status, 403);
  assert.equal((await lookup(mac, { ...user, sid: '' })).status, 401);
  assert.equal(db.prepare('SELECT COUNT(*) n FROM rate_limits').get().n, 0);
  assert.equal((await lookup("1' OR TRUE")).status, 400);
  const responses = await Promise.all(Array.from({ length: 11 }, () => lookup('0000001')));
  assert.equal(responses.filter((x) => x.status === 429).length, 1);
});

test('recherche exacte, commande expirée, aucune fuite de configuration ou de clé', async (t) => {
  const { lookup, db } = setup(t);
  for (const key of [mac, 'mk-00-00-00-00-01', 'dev', 'cust_1', 'ord_11111111', 'trace_1']) {
    const response = await lookup(key);
    assert.equal(response.status, 200);
    assert.match(response.headers.get('Cache-Control'), /no-store/);
    const data = await response.json();
    assert.doesNotMatch(JSON.stringify(data), /never-export/);
    const d = data.devices[0];
    assert.equal(d.app, 'Emotion TV');
    assert.equal(d.licenses[0].effective, 'expired');
    assert.equal(d.orders[0].state, 'expired');
    assert.equal(d.playback, null);
    assert.equal(d.findings[0].cause, 'DONNÉES INSUFFISANTES');
    assert.equal(d.sources[0].type, 'xtream');
  }
  assert.equal((await lookup('cust_')).status, 404);
  db.exec('DROP TABLE licenses');
  const error = await lookup(mac);
  assert.equal(error.status, 503);
  assert.doesNotMatch(await error.text(), /SQL|table|licenses/);
});

test('jumelage à 7 chiffres vivant et lié, sans consommation, statistiques Emotion pondérées', async (t) => {
  const { lookup, db, env } = setup(t);
  const bytes = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    bytes.encode(env.EMOTIONTV_SOURCE_KEY),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  async function sign(value, encoding) {
    return Buffer.from(await crypto.subtle.sign('HMAC', key, bytes.encode(value))).toString(encoding);
  }
  const tag = await sign('emotiontv-pair-v1:0123456', 'base64');
  db.prepare('INSERT INTO emotiontv_pairings VALUES(?,?,?,?,NULL,?)').run(
    tag,
    'dev',
    mac,
    'never-export',
    now + 60000,
  );
  const member = await sign('emotiontv-pilot-v1:device:dev', 'hex');
  db.prepare('INSERT INTO emotiontv_pilot_reports VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)').run(
    member,
    now - 1000,
    5,
    4,
    3200,
    2,
    2,
    1200,
    3,
    1,
    1,
    2,
    1,
  );
  const reply = await lookup('0123456');
  assert.equal(reply.status, 200);
  const body = await reply.json();
  assert.doesNotMatch(JSON.stringify(body), /0123456|never-export/);
  const d = body.devices[0];
  assert.equal(d.playback.first_frame_ms, 800);
  assert.equal(d.playback.zap_ms, 600);
  assert.equal(d.playback.network, 1);
  assert.equal(db.prepare('SELECT used_at FROM emotiontv_pairings').get().used_at, null);
  db.exec('UPDATE emotiontv_pairings SET used_at=1');
  assert.equal((await lookup('0123456')).status, 404);
  db.exec('UPDATE emotiontv_pairings SET used_at=NULL, expires_at=1');
  assert.equal((await lookup('0123456')).status, 404);
  db.exec("UPDATE emotiontv_pairings SET expires_at=9999999999999,key_hash='old'");
  assert.equal((await lookup('0123456')).status, 404);
});

test('parc, fenêtre et seuils explicites, pays et version sans inventer de cause', async (t) => {
  const { lookup, db } = setup(t);
  db.exec(`CREATE TABLE atlas_quality_samples(bucket INTEGER,scope TEXT,label TEXT,watching INTEGER,measured INTEGER,bad INTEGER);
    INSERT INTO atlas_quality_samples VALUES(${now},'country','BE',25,20,11),(${now},'country','FR',1,1,1),
    (${now},'version','Non identifiée · 3',30,20,12),(${now},'fleet','',26,21,12);
  `);
  const res = await lookup('');
  assert.equal(res.status, 200);
  const { findings } = await res.json();
  assert.equal(findings.find((x) => x.topic === 'Pays').n, 20);
  assert.equal(findings.find((x) => x.topic === 'Version').cause, 'DONNÉES INSUFFISANTES');
  for (const x of findings)
    for (const k of ['evidence', 'start', 'end', 'n', 'cause', 'confidence', 'action', 'verify'])
      assert.ok(Object.hasOwn(x, k));
});

test('chemin complet avec authentification, contrat du parc et session révoquée', async (t) => {
  t.mock.method(globalThis, 'fetch', () => assert.fail('Appel externe interdit'));
  const { pathToFileURL } = await import('node:url');
  const { default: worker } = await import(
    process.env.ATLAS_DIAGNOSTIC_ENTRY
      ? pathToFileURL(process.env.ATLAS_DIAGNOSTIC_ENTRY).href
      : './novatube4k-entry.js'
  );
  const { db, DB } = createD1({ extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  t.after(() => db.close());
  const env = {
    DB,
    ADMIN_SECRET: crypto.randomUUID(),
    SECRETS_KEY: crypto.randomUUID(),
    ACCOUNT_ENCRYPTION_KEY: crypto.randomUUID(),
    DEVICE_TOKEN_SECRET: crypto.randomUUID(),
  };
  let token;
  async function send(path, body) {
    const headers = { 'content-type': 'application/json' };
    if (token) headers.authorization = 'Bearer ' + token;
    return worker.fetch(
      new Request('https://fixture.test/api/v1/' + path, {
        method: 'POST',
        headers,
        body: JSON.stringify(body),
      }),
      env,
      { waitUntil() {} },
    );
  }
  assert.equal((await send('diagnostic', { query: '' })).status, 401);
  token = (await (await send('auth/login', { email: 'admin', password: env.ADMIN_SECRET })).json()).token;
  assert.ok(token);
  const scope = await send('diagnostic', { query: '' });
  assert.equal(scope.status, 200);
  assert.ok((await scope.json()).findings.length);
  db.exec('DELETE FROM auth_sessions');
  assert.equal((await send('diagnostic', { query: '' })).status, 401);
});

test('la MAC virtuelle Emotion suit le même contrôle que MK', async (t) => {
  const { db, lookup } = setup(t);
  db.exec("UPDATE devices SET mac='EM:00:00:00:00:01'");
  const result = await lookup('em0000000001');
  assert.equal(result.status, 200);
  assert.equal((await result.json()).devices[0].mac, 'EM:00:00:00:00:01');
});

test('recherche de jumelage ZUNO sur identifiant séparé et import confirmé distinct', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`DELETE FROM emotiontv_devices;
    CREATE TABLE zuno125_devices (device_id TEXT PRIMARY KEY, mac TEXT UNIQUE,key_hash TEXT);
    INSERT INTO zuno125_devices VALUES ('z125_fixture','${mac}','valid');
    CREATE TABLE zuno125_operations(id TEXT PRIMARY KEY,device_id TEXT,source_rev INTEGER,state TEXT,updated_at INTEGER);
    INSERT INTO zuno125_operations VALUES('operation_1','z125_fixture',8,'tv_contacted',${now});`);
  const result = await lookup('operation_1');
  assert.equal(result.status, 200);
  const d = (await result.json()).devices[0];
  assert.equal(d.app, 'ZUNO');
  assert.equal(d.imports[0].state, 'tv_contacted');
  assert.equal(d.imports[0].confirmed, false);
  db.exec("UPDATE zuno125_operations SET state='import_completed'");
  assert.equal((await (await lookup(mac)).json()).devices[0].imports[0].confirmed, true);
});

test('parc sur base sans colonne playing, ignorer une mesure périmée ou absente', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`CREATE TABLE presence(mac TEXT PRIMARY KEY,last_seen INTEGER,channel TEXT,quality INTEGER);
    INSERT INTO presence VALUES('${mac}',${now - 200000},'Test',21)`);
  const risk = async () =>
    (await (await lookup('')).json()).findings.find((f) => f.topic === 'Lecture en cours');
  assert.equal((await risk()).n, 0);
  db.exec(`UPDATE presence SET last_seen=${now}`);
  assert.equal((await risk()).n, 1);
  db.exec('UPDATE presence SET quality=NULL');
  assert.equal((await risk()).n, 0);
});

test('un reçu historique contradictoire ne prouve ni application ni délai de réception', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`ALTER TABLE box_orders ADD COLUMN result TEXT;
    ALTER TABLE box_orders ADD COLUMN error_code TEXT;
    ALTER TABLE box_orders ADD COLUMN applied_rev INTEGER;
    UPDATE box_orders SET state='applied',applied_srv=${now},received_srv=${now},result='refused',applied_rev=12;`);
  const read = async () => (await (await lookup(mac)).json()).devices[0].orders[0];
  for (const [result, code, rev] of [
    ['refused', null, 12],
    ['ok', 'failed', 12],
    ['ok', null, 13],
    ['ok', null, null],
  ]) {
    db.prepare('UPDATE box_orders SET result=?,error_code=?,applied_rev=?').run(result, code, rev);
    const order = await read();
    assert.equal(order.state, 'unconfirmed');
    assert.equal(order.applied, null);
    assert.equal(order.received, null);
  }
  db.exec("UPDATE box_orders SET applied_rev=12,result='config_saved'");
  assert.equal((await read()).state, 'config_saved');
  db.exec("UPDATE box_orders SET result='ok'");
  assert.equal((await read()).state, 'applied');
});

test('la dernière liste reste visible après vingt autres opérations', async (t) => {
  const { db, lookup } = setup(t);
  for (let i = 0; i < 22; i++)
    db.prepare("INSERT INTO box_orders(order_id,kind,created_at,state,mac) VALUES(?,'other',?,'sent',?)").run(
      'other_' + i,
      now,
      mac,
    );
  const d = (await (await lookup(mac)).json()).devices[0];
  assert.equal(d.orders.length, 20);
  assert.equal(d.findings[1].n, 1);
  assert.match(d.findings[1].evidence, /expired/);
});

test('fiche ZUNO séparée avec preuve d’installation et sans compte commun', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`CREATE TABLE zuno125_devices (device_id TEXT PRIMARY KEY, mac TEXT UNIQUE,key_hash TEXT,last_seen_at INTEGER);
    INSERT INTO zuno125_devices VALUES ('z125_fixture','MK:00:00:00:00:77','valid',${now});
    CREATE TABLE zuno125_operations(id TEXT PRIMARY KEY,device_id TEXT,source_rev INTEGER,state TEXT,updated_at INTEGER);
    INSERT INTO zuno125_operations VALUES('operation_2','z125_fixture',8,'tv_contacted',${now});`);
  for (const key of ['MK:00:00:00:00:77', 'operation_2', 'z125_fixture']) {
    const result = await lookup(key);
    assert.equal(result.status, 200);
    const d = (await result.json()).devices[0];
    assert.equal(d.app, 'ZUNO');
    assert.equal(d.licenses.length, 0);
    assert.equal(d.imports[0].confirmed, false);
  }
  db.exec('UPDATE zuno125_devices SET key_hash=NULL');
  assert.equal((await lookup('operation_2')).status, 404);
});

test('MAC physique normalisée, refus des installations ambiguës et lecture DVR facultative', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`ALTER TABLE emotiontv_devices ADD COLUMN raw_mac TEXT;
    UPDATE emotiontv_devices SET raw_mac='AABBCCDD0001';
    ALTER TABLE emotiontv_devices DROP COLUMN dvr_enabled;`);
  for (const key of ['AA:BB:CC:DD:00:01', 'aabbccdd0001']) {
    const result = await lookup(key);
    assert.equal(result.status, 200);
    const d = (await result.json()).devices[0];
    assert.equal(d.app, 'Emotion TV');
    assert.equal(d.dvr, null);
  }
  db.exec(`CREATE TABLE novatube4k_devices(device_id TEXT,mac TEXT,raw_mac TEXT,device_key_hash TEXT);
    INSERT INTO devices(id,mac) VALUES('dev2','MK:00:00:00:00:02');
    INSERT INTO novatube4k_devices VALUES('dev2','MK:00:00:00:00:02','AABBCCDD0001','valid')`);
  assert.equal((await lookup('aabbccdd0001')).status, 409);
});

test('parc sans qualité, absence de recyclage du score et échéances exclusivement futures', async (t) => {
  const { db, lookup } = setup(t);
  db.exec(`CREATE TABLE presence(mac TEXT PRIMARY KEY,channel TEXT,last_seen INTEGER);
    INSERT INTO presence VALUES('${mac}','Test',${now});`);
  const result = await lookup('');
  assert.equal(result.status, 200);
  assert.ok((await result.json()).findings.find((f) => f.topic === 'Non-renouvellement').start >= now);
  db.exec(`ALTER TABLE presence ADD COLUMN quality INTEGER;
    UPDATE presence SET quality=20;
    CREATE TABLE atlas_online_reports(mac TEXT,signal_at INTEGER,playing INTEGER,quality INTEGER);
    INSERT INTO atlas_online_reports VALUES('${mac}',${now - 100000},1,30)`);
  const risk = async () =>
    (await (await lookup('')).json()).findings.find((f) => f.topic === 'Lecture en cours');
  assert.equal((await risk()).n, 0);
  db.exec('UPDATE atlas_online_reports SET signal_at=' + now);
  assert.equal((await risk()).n, 1);
});
