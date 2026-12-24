// Exercice de restauration local du schéma Atlas et de ses tables dynamiques.
// Aucun chemin, fichier externe, secret ou compte de production n'est accepté.
import test from 'node:test';
import assert from 'node:assert/strict';
import { backup, DatabaseSync } from 'node:sqlite';
import { mkdtemp, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { sealField, openField } from './secret_box.js';
import { ensurePanelAlertsSchema } from './panel-alerts.js';
import { createOrder, ensureOrderTables, recordAck } from './box_orders.js';

test('restauration SQLite isolée, cohérence des relations et reprise des commandes et alertes', async t => {
  const dir = await mkdtemp(join(tmpdir(), 'atlas-restore-test-'));
  t.after(() => rm(dir, {recursive:true,force:true}));
  const { DB, db } = createD1();
  t.after(() => db.close());
  const env = { DB, SOURCE_ENCRYPTION_KEY: crypto.randomUUID() };
  const secret = crypto.randomUUID();
  await ensureOrderTables(env);
  await ensurePanelAlertsSchema(env);
  const mac = 'MK:01:02:03:04:05';
  const now = Date.now();
  const app = db.prepare('SELECT id FROM apps LIMIT 1').get().id;
  await DB.batch([
    DB.prepare('INSERT INTO customers (id,created_at,updated_at) VALUES (?,?,?)').bind('cus_fixture',now,now),
    DB.prepare('INSERT INTO devices (id,customer_id,mac,first_seen_at,last_seen_at) VALUES (?,?,?,?,?)')
      .bind('dev_fixture','cus_fixture',mac,now,now),
    DB.prepare('INSERT INTO licenses (id,device_id,customer_id,app_id,plan,started_at,expires_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)')
      .bind('lic_fixture','dev_fixture','cus_fixture',app,'yearly',now,now+365*86400000,now,now),
    DB.prepare('INSERT INTO payments (id,customer_id,license_id,amount_cents,gateway,status,paid_at,created_at) VALUES (?,?,?,?,?,?,?,?)')
      .bind('pay_fixture','cus_fixture','lic_fixture',100,'manual','succeeded',now,now),
    DB.prepare('INSERT INTO playlists (id,license_id,type,password_enc,updated_at) VALUES (?,?,?,?,?)')
      .bind('list_fixture','lic_fixture','xtream',await sealField(env,secret),now),
  ]);
  const id = await createOrder(env,{mac,kind:'restart',traceId:'trace-fixture'});
  assert.ok(id);
  await recordAck(env,mac,{order_id:id,state:'received'});
  const tables = ['apps','customers','devices','licenses','payments','playlists','box_orders','panel_alert_events'];
  const snapshot = conn => tables.map(name => conn.prepare('SELECT * FROM '+name+' ORDER BY rowid').all());
  const expected = snapshot(db);
  assert.equal(expected.at(-1).length,2);
  assert.ok(!JSON.stringify(expected).includes(secret));
  const file = join(dir,'snapshot.sqlite');
  await backup(db,file);
  // Mutation de la seule base de test après la sauvegarde, sans toucher à la copie.
  db.prepare("UPDATE licenses SET status='frozen' WHERE id='lic_fixture'").run();
  assert.notDeepEqual(snapshot(db),expected);
  const copy = new DatabaseSync(file,{readOnly:true});
  const restored = join(dir,'restored.sqlite');
  try { await backup(copy,restored); } finally { copy.close(); }
  const live = new DatabaseSync(restored);
  try {
    assert.equal(live.prepare('PRAGMA integrity_check').get().integrity_check,'ok');
    assert.deepEqual(live.prepare('PRAGMA foreign_key_check').all(),[]);
    assert.deepEqual(snapshot(live),expected);
    assert.equal(live.prepare('SELECT state FROM box_orders').get().state,'received');
    const stored = live.prepare('SELECT password_enc FROM playlists').get().password_enc;
    assert.ok(await openField(env,stored) === secret);
    assert.notEqual(await openField({},stored),secret);
    live.prepare('UPDATE licenses SET expires_at=expires_at+1000,updated_at=updated_at+1000').run();
    assert.equal(live.prepare('SELECT COUNT(*) n FROM panel_alert_events').get().n,3);
  } finally { live.close(); }
});
