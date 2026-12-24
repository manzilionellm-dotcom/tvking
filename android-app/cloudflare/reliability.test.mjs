// Exécution locale, aucune identité réelle ni sortie réseau.
import test from 'node:test';
import assert from 'node:assert/strict';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { apiV1, logAudit } from './api_v1.js';
import { saveBlackBox, readBlackBox } from './blackbox_journal.js';

const marker = 'private-fixture-value';
const account = { type: 'admin', id: 'adm_fixture' };
const mac = 'MK:11:22:33:44:55';
async function fixture(t) {
  const local = createD1({ extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  const env = { DB: local.DB, ADMIN_SECRET: crypto.randomUUID(), ACCOUNT_ENCRYPTION_KEY: crypto.randomUUID() };
  t.after(() => local.db.close());
  const login = await apiV1(new Request('https://fixture.test/api/v1/auth/login', {
    method:'POST', body:JSON.stringify({ email:'admin', password:env.ADMIN_SECRET }),
  }), env);
  assert.equal(login.status,200);
  const {token} = await login.json();
  const api = path => apiV1(new Request('https://fixture.test/api/v1/' + path,
    { headers:{ Authorization:'Bearer ' + token } }), env);
  return {...local, env, api};
}

test('erreur interne exploitable sans exception brute, identifiant client ou URL', async t => {
  const lines = [];
  t.mock.method(console,'error',(...values)=>lines.push(values.join(' ')));
  const env = { get DB() { throw new Error('D1_ERROR: no such column: ' + marker); } };
  const response = await apiV1(new Request('https://fixture.test/api/v1/devices/' + mac,
    { headers:{'X-Request-Id':marker} }),env);
  assert.equal(response.status,500);
  const body = await response.json();
  const log = JSON.parse(lines[0]);
  assert.ok(!JSON.stringify([lines,body]).includes(marker));
  assert.equal(log.route,'/api/v1/devices');
  assert.equal(log.message,'db_schema');
  assert.equal(log.request_id,body.request_id);
});

test('journal appareil masqué avant stockage et à la relecture des anciennes entrées', async t => {
  const {env,db,faults} = await fixture(t);
  const raw = ['Authorization: Bearer '+marker,'Cookie: session='+marker,
    'X-Device-Key: '+marker,'{"password":"'+marker+'","apiKey":"'+marker+'"}',
    'refresh_token='+marker,'MAC Atlas : '+mac,'03/10 [SON] HE-AAC'].join('\n');
  await saveBlackBox(env,mac,raw);
  const row = db.prepare('SELECT body FROM device_blackbox').get();
  assert.ok(!row.body.includes(marker) && !row.body.includes(mac));
  db.prepare('UPDATE device_blackbox SET body=?').run(raw);
  const {body} = await readBlackBox(env,mac);
  assert.ok(!body.includes(marker) && !body.includes(mac));
  assert.match(body,/HE-AAC/);
  faults.add({match:/SELECT body, updated_at FROM device_blackbox/});
  await assert.rejects(readBlackBox(env,mac));
});

test('audit privé limité aux données techniques, y compris les anciens événements', async t => {
  const {env,db,api} = await fixture(t);
  const request = new Request('https://fixture.test/api/v1/devices/'+mac,{headers:{'User-Agent':marker,'X-Request-Id':marker}});
  const facts = {status:'active',took_ms:3,foo:marker,notes:marker,nested:{password:marker},mac};
  await logAudit(env,request,account,'http.write',{type:'route',id:mac},null,facts);
  const rows = db.prepare('SELECT * FROM audit_logs').all();
  assert.ok(!JSON.stringify(rows).includes(marker) && !JSON.stringify(rows).includes(mac));
  assert.equal(rows.find(r=>r.target_type==='session').target_id,null);
  assert.deepEqual(JSON.parse(rows.at(-1).after_json),{status:'active',took_ms:3});
  db.prepare('UPDATE audit_logs SET after_json=?').run(JSON.stringify(facts));
  const history = await api('audit-logs');
  assert.equal(history.status,200);
  assert.ok(!(await history.text()).includes(marker));
});

test('export propriétaire explicite, sans clé de configuration et échec visible si lecture interrompue', async t => {
  const {db,api,faults} = await fixture(t);
  db.exec('CREATE TABLE app_config(key TEXT PRIMARY KEY,value TEXT)');
  db.prepare('INSERT INTO app_config VALUES(?,?)').run('gold_key_enc',marker);
  db.prepare('INSERT INTO app_config VALUES(?,?)').run('theme_name','fixture-theme');
  const response = await api('backup');
  assert.equal(response.status,200);
  const dump = await response.json();
  assert.equal(dump.tables.admin_users.length,1);
  assert.equal(dump.restorable,false);
  assert.ok(Array.isArray(dump.absent_tables));
  assert.equal(dump.tables.app_config[0].value,'fixture-theme');
  assert.ok(!JSON.stringify(dump).includes(marker));
  assert.ok(!('password_hash' in dump.tables.admin_users[0]));
  faults.add({ match:/SELECT \* FROM payments/ });
  assert.equal((await api('backup')).status,503);
});
