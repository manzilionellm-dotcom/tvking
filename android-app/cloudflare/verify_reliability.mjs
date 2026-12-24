// Exécute le point d'entrée de l'assemblage hors ligne, avec D1 en mémoire.
import { createD1 } from './test_support/d1_sqlite.mjs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
import test from 'node:test';
import assert from 'node:assert/strict';

if (process.argv.length !== 3) throw new Error('Dossier candidat requis');
globalThis.fetch = () => { throw new Error('Aucun réseau autorisé'); };
const entry = await import(pathToFileURL(resolve(process.argv[2],'emotiontv-main.js')).href);

function namespace(Type) {
  const values = new Map();
  const instance = new Type({storage:{
    transactionSync: action => action(), kv: {
      put:(key,value) => values.set(key,structuredClone(value)),
      get:key => structuredClone(values.get(key)),
    },
  }});
  return { getByName: () => ({ fetch:(url,opts) => instance.fetch(new Request(url,opts)) }) };
}

test('export assemblé, propriétaire, audit et sauvegarde interrompue en cas de panne D1', async t => {
  const { db, DB, faults } = createD1({ extraSql: ['ALTER TABLE resellers ADD COLUMN parent_reseller_id TEXT'] });
  t.after(() => db.close());
  const env = { DB, ADMIN_SECRET:crypto.randomUUID(), ACCOUNT_ENCRYPTION_KEY:crypto.randomUUID(),
    IP_RATE_LIMITER:namespace(entry.IpRateLimiter), NOVA_INSTALLATIONS:namespace(entry.NovaInstallation) };
  const ctx = { waitUntil() {}, passThroughOnException() {} };
  const logs = [];
  t.mock.method(console,'error',(...values)=>logs.push(values.join(' ')));
  const marker = 'private-fixture-value';
  const base = 'https://fixture.test/api/v1/';
  const login = await entry.default.fetch(new Request(base+'auth/login', {
    method:'POST', headers:{ 'Content-Type':'application/json','User-Agent':marker },
    body:JSON.stringify({ email:'admin',password:env.ADMIN_SECRET }),
  }),env,ctx);
  assert.equal(login.status,200);
  const {token} = await login.json();
  const api = path => entry.default.fetch(new Request(base + path, {
    headers:{ Authorization:'Bearer '+token,'X-Request-Id':marker },
  }),env,ctx);
  const exportResult = await api('backup');
  assert.equal(exportResult.status,200);
  const dump = await exportResult.json();
  assert.equal(dump.tables.admin_users.length,1);
  assert.equal(dump.restorable,false);
  const audit = await api('audit-logs');
  assert.equal(audit.status,200);
  const rows = await audit.json();
  assert.ok(rows.items.some(row=>row.action==='session.login' && row.target_id === null));
  faults.add({match:/SELECT \* FROM payments/,error:new Error('D1_ERROR: '+marker)});
  assert.equal((await api('backup')).status,503);
  assert.ok(logs.some(line=>line.includes('export_failed')));
  assert.ok(!JSON.stringify([dump,rows,logs]).includes(marker));
});
