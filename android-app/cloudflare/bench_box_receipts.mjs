// Laboratoire Node 24. Aucun accès extérieur, SQL uniquement en mémoire.
// Une salve du simulateur lance les accusés de 20 appareils en concurrence
// logique. La boucle Node et SQLite s'exécutent sur un seul thread.
import { performance } from 'node:perf_hooks';
import { createD1 } from './test_support/d1_sqlite.mjs';
import { ensureOrderTables, percentile, recordAck } from './box_orders.js';

globalThis.fetch = () => { throw new Error('Réseau interdit dans le laboratoire'); };
const concurrency = 20;
const levels = [100, 1_000, 10_000, 100_000];
const limit = Number(process.argv[2] || levels.at(-1));
if (!levels.includes(limit)) throw new Error('Choisir 100, 1000, 10000 ou 100000');

async function run(count) {
  const env = createD1({ schema: false });
  const { db } = env;
  const latencies = [];
  try {
    await ensureOrderTables(env);
    const insert = db.prepare(`INSERT INTO box_orders (order_id, mac, kind, config_rev, state, created_at, updated_at)
      VALUES (?, ?, 'source', 1, 'sent', ?, ?)`);
    const insertRev = db.prepare(`INSERT INTO source_revisions (mac, rev, state, panel_json, item_count, created_at)
      VALUES (?, 1, 'published', '[]', 0, ?)`);
    const start = Date.now();
    db.exec('BEGIN');
    for (let i = 0; i < count; i++) {
      insert.run('ord_labo-0000-' + i, 'labo-' + i, start, start);
      insertRev.run('labo-' + i, start);
    }
    db.exec('COMMIT');

    async function replay(i) {
      const mac = 'labo-' + i;
      const order_id = 'ord_labo-0000-' + i;
      const before = performance.now();
      await Promise.all([
        recordAck(env, mac, { order_id, state: 'received' }),
        recordAck(env, mac, { order_id, state: 'applied', config_rev: 1 }),
      ]);
      latencies.push(performance.now() - before);
    }
    const before = performance.now();
    for (let offset = 0; offset < count; offset += concurrency) {
      await Promise.all(Array.from({ length: concurrency }, (_, j) => replay(offset + j)));
    }
    const elapsed = performance.now() - before;
    const { consistent } = db.prepare(`SELECT COUNT(*) AS consistent FROM box_orders o
      JOIN source_revisions r ON r.mac=o.mac AND r.rev=o.config_rev
      WHERE o.state='applied' AND r.state='acknowledged'`).get();
    console.log(JSON.stringify({ node: process.version, devices: count, concurrency, consistent,
      incomplete: count - consistent, elapsed_ms: Math.round(elapsed),
      local_pair_p95_ms: Number(percentile(latencies, 95).toFixed(3)) }));
    if (consistent !== count) process.exitCode = 1;
  } finally {
    db.close();
  }
}

for (const count of levels) if (count <= limit) await run(count);
