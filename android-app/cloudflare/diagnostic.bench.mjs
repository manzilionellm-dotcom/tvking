// SQLite en mémoire, toutes les données sont locales. Inclut le routage
// du diagnostic et son quota. La vérification distante /auth/me est simulée.
import { createD1 } from './test_support/d1_sqlite.mjs';
import { handleNovatubePanelAdmin } from './novatube4k-panel-admin.js';
import assert from 'node:assert/strict';

for (const size of [100, 1000, 10000, 100000]) {
  const { db, DB } = createD1({ schema: false });
  db.exec(`CREATE TABLE devices(id TEXT PRIMARY KEY, mac TEXT UNIQUE,customer_id TEXT,device_model TEXT,
    android_release TEXT,app_version TEXT,block_status TEXT,last_seen_at INTEGER);
    CREATE INDEX by_client ON devices(customer_id);
    CREATE TABLE box_orders(order_id TEXT PRIMARY KEY,mac TEXT,trace_id TEXT,kind TEXT,state TEXT,
      created_at INTEGER,received_srv INTEGER,applied_srv INTEGER,failed_srv INTEGER,config_rev INTEGER);
    CREATE INDEX by_mac ON box_orders(mac,created_at);
    CREATE INDEX by_trace ON box_orders(trace_id);
    CREATE TABLE licenses(device_id TEXT,app_id TEXT,status TEXT,plan TEXT,expires_at INTEGER);
    CREATE INDEX by_device ON licenses(device_id);
    CREATE TABLE rate_limits(k TEXT PRIMARY KEY,count INTEGER,window_start INTEGER);
    CREATE TABLE presence(mac TEXT PRIMARY KEY,last_seen INTEGER,playing INTEGER,quality INTEGER);
    CREATE TABLE device_sources(mac TEXT PRIMARY KEY,type TEXT,updated_at INTEGER);
    CREATE TABLE source_revisions(mac TEXT,rev INTEGER,state TEXT,item_count INTEGER,acked_at INTEGER,
      rollback_of INTEGER,PRIMARY KEY(mac,rev));
    CREATE TABLE panel_alert_events(mac TEXT,created_at INTEGER,source_kind TEXT,type TEXT);
    WITH RECURSIVE seq(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM seq WHERE i<${size})
      INSERT INTO devices SELECT 'dev_'||i,printf('MK:00:00:%02X:%02X:%02X',i>>16,(i>>8)&255,i&255),
      'cust_'||i,'TV','12','2',NULL,unixepoch()*1000 FROM seq;
    INSERT INTO box_orders SELECT 'ord_'||rowid,mac,'ref_'||rowid,'source','sent',last_seen_at,NULL,NULL,NULL,1 FROM devices;
    INSERT INTO licenses SELECT id,'demo','active','trial',last_seen_at+600000 FROM devices;
    INSERT INTO panel_alert_events SELECT mac,last_seen_at,'box_orders','problem' FROM devices;`);
  const gate = {
    fetch: () => Response.json({ user: { role: 'super_admin', sub: 'fixture', sid: 'fixture' } }),
  };
  const run = async () => {
    const times = [];
    for (let i = 0; i < 55; i++) {
      const row = 1 + ((i * 7919) % size);
      const query = ['cust_', 'ord_', 'ref_', 'dev_'][i % 4] + row;
      const req = new Request('https://unit.invalid/api/v1/diagnostic', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ query }),
      });
      const start = performance.now();
      const response = await handleNovatubePanelAdmin(req, { DB }, {}, gate);
      const value = await response.json();
      const ms = performance.now() - start;
      assert.equal(response.status, 200);
      assert.equal(value.devices[0].orders[0].id, 'ord_' + row);
      if (i >= 5) times.push(ms);
    }
    const p95 = times.sort((a, b) => a - b)[Math.ceil(times.length * 0.95) - 1];
    return Number(p95.toFixed(3));
  };
  const initial = await run();
  db.exec(
    "CREATE INDEX IF NOT EXISTS idx_panel_alert_problem_mac_time ON panel_alert_events(mac,created_at) WHERE type='problem'; DELETE FROM rate_limits",
  );
  console.log(JSON.stringify({ size, samples: 50, p95_ms: initial, indexed_ms: await run() }));
  db.close();
}
