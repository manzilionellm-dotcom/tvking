// Laboratoire Node uniquement. Pas de route publique, pas de minuterie, pas
// de réseau ni d'écriture dans les tables de l'application ou du Worker.
import { DatabaseSync } from 'node:sqlite';
import { ORDER_TTL_MS } from '../box_orders.js';
import { NOVATUBE4K_APP_ID } from '../novatube4k.js';

const FIRST_WAIT = 15_000;
const NEXT_WAIT = 45_000;
const MAX_ATTEMPTS = 2;

// L'appareil doit être celui de l'ordre ET du client actuels. Aucune
// lecture des listes, clés, adresses de flux ou informations de paiement.
const SELECT_EVIDENCE = `
  SELECT o.state, o.config_rev, o.created_at, o.t3_published, o.received_srv,
    o.applied_srv, o.failed_srv, o.applied_rev, o.result,
    r.state AS revision_state, r.acked_at, r.ack_result, n.last_served_rev,
    p.served_at, (SELECT MAX(rev) FROM source_revisions WHERE mac=o.mac) AS latest
  FROM box_orders o
  JOIN devices d ON d.id=o.device_id AND d.mac=o.mac AND d.customer_id=o.customer_id
  JOIN novatube4k_devices n ON n.device_id=d.id AND n.mac=d.mac
  JOIN novatube4k_order_delivery p ON p.mac=o.mac AND p.order_id=o.order_id
  JOIN source_revisions r ON r.mac=o.mac AND r.rev=o.config_rev
  JOIN apps a ON a.id=? AND a.is_active=1
  JOIN licenses l ON l.device_id=d.id AND l.customer_id=d.customer_id AND l.app_id=a.id
  WHERE o.order_id=? AND o.mac=? AND o.kind='source' AND o.config_rev>0
    AND r.item_count>0 AND r.rollback_of IS NULL
    AND COALESCE(d.block_status, 'active')='active'
    AND l.status='active' AND l.started_at<=? AND
      (l.expires_at>? OR (l.expires_at IS NULL AND l.plan='lifetime'))
    AND NOT EXISTS (SELECT 1 FROM box_orders b WHERE b.mac=o.mac AND b.order_id<>o.order_id
      AND b.config_rev=o.config_rev AND b.kind IN ('source','source_clear','reset'))`;

function decide(row, last, now, mode) {
  if (last && last.at_ms > now) return 'clock_regression';
  if (row.latest !== row.config_rev || (last && last.rev !== row.config_rev)) return 'replaced';
  if (row.state === 'failed' || row.failed_srv || row.revision_state === 'rejected_by_box') return 'failed';
  if (row.state === 'applied' || row.applied_srv || row.revision_state === 'acknowledged' || row.acked_at) {
    // Un accusé tardif reste une preuve. Un simple /state ne suffit pas.
    return row.state === 'applied' && row.applied_srv > 0 && row.applied_rev === row.config_rev
      && row.result === 'config_saved' && row.revision_state === 'acknowledged'
      && row.acked_at > 0 && row.ack_result === 'config_saved' ? 'config_saved' : 'manual_review';
  }
  if (row.state === 'expired' || now - row.created_at >= ORDER_TTL_MS) return 'expired';
  if (row.last_served_rev === row.config_rev) return 'served';
  if (row.received_srv || row.state === 'received') return 'received';
  if (mode === 'cancel') return 'cancelled';
  // Une observation ultérieure incohérente ne redémarre jamais une reprise.
  if (last && last.decision !== 'reread') return 'manual_review';
  if (row.state !== 'sent' || row.revision_state !== 'published' || row.last_served_rev > row.config_rev
      || !(row.created_at > 0 && row.served_at >= row.created_at && row.t3_published >= row.created_at)) {
    return 'manual_review';
  }
  const eligibleAt = Math.max(row.served_at + FIRST_WAIT, row.t3_published + FIRST_WAIT,
    last ? last.at_ms + NEXT_WAIT : 0);
  if (now < eligibleAt) return 'cooldown';
  if (last?.attempt >= MAX_ATTEMPTS) return 'manual_review';
  return mode === 'preview' ? 'would_reread' : 'reread';
}

function evaluate(db, { mac, orderId, mode, now }) {
  const rows = db.prepare(SELECT_EVIDENCE).all(NOVATUBE4K_APP_ID, orderId, mac, now, now);
  const exists = db.prepare("SELECT 1 FROM sqlite_temp_master WHERE name='source_repair_log'").get();
  const last = exists && db.prepare('SELECT * FROM temp.source_repair_log WHERE order_id=? ORDER BY seq DESC LIMIT 1')
    .get(orderId);
  // Si les droits ou l'appairage disparaissent en cours de reprise,
  // abandonner la tentative. Une autre MAC ne peut pas l'annuler.
  const row = rows.length === 1 ? rows[0] : last && db.prepare(
    "SELECT state,config_rev FROM box_orders WHERE order_id=? AND mac=? AND kind='source'"
  ).get(orderId, mac);
  if (!row) return { decision: 'ineligible' };
  const decision = rows.length === 1 ? decide(row, last, now, mode) : 'ineligible';
  const attempt = (last?.attempt || 0) + Number(decision === 'reread');
  const result = { decision, attempt };
  if (mode === 'preview' || ['cooldown', 'clock_regression'].includes(decision)
      || (decision === last?.decision && decision !== 'reread')) return result;

  // Cet indicateur de surveillance constitue le seul état modifiable.
  // Une fin de tentative le ramène au repos sans effacer les preuves.
  db.exec(`CREATE TEMP TABLE IF NOT EXISTS source_repair_pending (
      order_id TEXT PRIMARY KEY, attempt INTEGER NOT NULL);
    CREATE TEMP TABLE IF NOT EXISTS source_repair_log (
      seq INTEGER PRIMARY KEY, order_id TEXT, rev INTEGER, at_ms INTEGER,
      previous_attempt INTEGER, observed_state TEXT, decision TEXT, attempt INTEGER)`);
  const previous = db.prepare('DELETE FROM temp.source_repair_pending WHERE order_id=? RETURNING attempt')
    .get(orderId);
  if (decision === 'reread') {
    db.prepare('INSERT INTO temp.source_repair_pending VALUES (?,?)').run(orderId, attempt);
    result.wakeup = { action: 'reread_state', orderId, rev: row.config_rev };
  }
  db.prepare(`INSERT INTO temp.source_repair_log
    (order_id,rev,at_ms,previous_attempt,observed_state,decision,attempt) VALUES (?,?,?,?,?,?,?)`)
    .run(orderId, row.config_rev, now, previous?.attempt ?? null, row.state, decision, attempt);
  return result;
}

export function sourceRepair(db, { mac, orderId, mode = 'preview', now = Date.now() }) {
  if (!(db instanceof DatabaseSync) || db.prepare('PRAGMA database_list').all()
    .some(r => r.file || !['main', 'temp'].includes(r.name))) throw new Error('memory_only');
  if (!['preview', 'simulate', 'cancel'].includes(mode) || !Number.isSafeInteger(now) || now < 1
      || typeof mac !== 'string' || typeof orderId !== 'string' || !/^ord_[a-z0-9-]{8,64}$/i.test(orderId)) {
    throw new Error('invalid_lab_input');
  }
  db.exec('SAVEPOINT source_repair');
  try {
    const result = evaluate(db, { mac, orderId, mode, now });
    db.exec('RELEASE source_repair');
    return result;
  } catch (error) {
    // Aucun réveil ne sort du moteur si la journalisation a échoué.
    db.exec('ROLLBACK TO source_repair; RELEASE source_repair');
    throw error;
  }
}
