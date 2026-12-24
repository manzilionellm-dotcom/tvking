// SQLite en mémoire uniquement, aucune URL ni connexion à D1 externe.
import assert from 'node:assert/strict';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { ensurePanelAlertsSchema } from './panel-alerts.js';
import { listIncidents } from './panel-incidents.js';

const { DB, db } = createD1();
try {
  await ensurePanelAlertsSchema({ DB });
  const now = Date.now();
  const insert = db.prepare(`INSERT INTO panel_alert_events
    (event_id,dedupe_key,type,mac,app_id,created_at,title,message,url,source_kind,source_id)
    VALUES(?,?,'problem',?,'app_fixture',?,'Vérification','Détection',?,'recovery',?)`);
  let seq = 0;
  console.log(JSON.stringify({ node: process.version, sqlite: db.prepare('select sqlite_version() v').get().v }));
  for (const events of [100, 1000, 10000, 100000]) {
    db.exec('BEGIN');
    while (seq < events) {
      const mac = 'MK:00:00:00:' + Math.floor(seq / 100).toString(16).padStart(4,'0').toUpperCase().match(/../g).join(':');
      const id = 'pae_test_' + seq++;
      insert.run(id,id,mac,now,'/devices?mac=' + mac,id);
    }
    db.exec('COMMIT');
    const timings = [];
    for (let round=0; round<23; round++) {
      const start = performance.now();
      const page = await listIncidents(DB, 'fixture', { limit:50, before:events+1, through:events }, now);
      if (round>=3) timings.push(performance.now()-start);
      assert.equal(page.unread_count,events);
      assert.equal(page.unread_incidents,events/100);
      assert.equal(page.items[0].occurrences,100);
    }
    timings.sort((a,b)=>a-b);
    console.log(JSON.stringify({events, devices:events/100, alertsPerDevice:100, measurements:timings.length,
      p95_ms:Number(timings[Math.ceil(timings.length*.95)-1].toFixed(2))}));
  }
} finally { db.close(); }
