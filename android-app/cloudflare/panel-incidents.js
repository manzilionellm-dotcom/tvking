// Les événements restent la seule source de vérité. Les dossiers sont calculés
// à la lecture, sans écrasement du journal ni migration des données existantes.
// La clé technique (dont la MAC et parfois le code de l'erreur) reste dans D1.
import { panelAlertPayload } from './panel-alerts.js';

const WINDOW_MS = 10 * 60_000;

async function projection(db) {
  // Les anciennes installations ne possèdent pas toutes le journal d'ordres.
  // Une panne de commande sans cause identifiable doit rester distincte.
  const orders = await db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name='box_orders'").first();
  return `WITH events AS (
    SELECT e.seq, e.event_id, e.created_at, e.mac,
      CASE
        WHEN e.type='problem' AND e.source_kind='recovery'
          THEN json_array(e.source_kind, e.app_id)
        WHEN e.type='problem' AND e.source_kind='novatube_blackbox'
          THEN json_array(e.source_kind, e.app_id, e.source_id)
        ${orders ? `WHEN e.type='problem' AND e.source_kind='box_orders' AND o.error_code<>''
          THEN json_array(e.source_kind, e.app_id, o.kind, o.op, o.error_code)` : ''}
        ELSE e.event_id
      END AS cause
    FROM panel_alert_events e
    ${orders ? `LEFT JOIN box_orders o ON e.source_kind='box_orders' AND o.order_id=e.source_id AND o.mac=e.mac` : ''}
  )`;
}

function publicEvent(row) {
  const payload = panelAlertPayload(row);
  // Ne jamais occulter un enregistrement illisible ni renvoyer son texte brut.
  if (!payload) throw new Error('invalid_alert');
  return { ...payload, seq: row.seq, created_at: row.created_at, read_at: row.read_at ?? null };
}

function incident(row) {
  const item = publicEvent(row);
  const devices = row.recent ? row.devices : 0;
  // La corrélation temporelle signale un risque collectif, sans attribuer
  // une cause commune ni déduire un rétablissement du silence.
  const priority = item.type !== 'problem' ? 'P3' : devices >= 10 ? 'P0'
    : devices >= 3 || row.source_kind === 'recovery' || row.recent >= 3 ? 'P1' : 'P2';
  return { ...item, read_at: row.unread ? null : item.read_at,
    first_at: row.first_at, occurrences: row.occurrences, unread: row.unread,
    priority, scope: devices > 1 ? 'collective' : 'individual', recent_devices: devices };
}

export async function listIncidents(db, actor, { before, through, limit }, now) {
  // Une même requête pour les compteurs et les lignes, sans lecture incohérente
  // si une nouvelle alerte arrive entre deux pages. Le curseur descend par seq.
  const { results } = await db.prepare(`${await projection(db)}, dossiers AS (
    SELECT e.mac, e.cause, MAX(e.seq) AS last_seq, MIN(e.created_at) AS first_at,
      COUNT(*) AS occurrences, COUNT(*) - COUNT(r.event_id) AS unread,
      SUM(e.created_at BETWEEN ? AND ?) AS recent, MAX(r.read_at) AS read_at
    FROM events e LEFT JOIN panel_alert_reads r ON r.event_id=e.event_id AND r.actor_id=?
    WHERE e.seq<=? GROUP BY e.mac, e.cause
  ), signals AS (
    SELECT cause, COUNT(*) AS devices FROM dossiers WHERE recent>0 GROUP BY cause
  ), totals AS (
    SELECT MAX(last_seq) AS snapshot, SUM(unread>0) AS pending, SUM(unread) AS outstanding FROM dossiers
  ), page AS (
    SELECT * FROM dossiers WHERE last_seq<? ORDER BY last_seq DESC LIMIT ?
  )
  SELECT t.*, p.first_at,p.occurrences,p.unread,p.recent,p.read_at,s.devices,
    e.seq,e.event_id,e.type,e.created_at,e.title,e.message,e.url,e.source_kind
  FROM totals t LEFT JOIN page p ON 1 LEFT JOIN signals s ON s.cause=p.cause
  LEFT JOIN panel_alert_events e ON e.seq=p.last_seq ORDER BY p.last_seq DESC`)
    .bind(now - WINDOW_MS, now, actor, through, before, limit + 1).all();
  const totals = results[0];
  const items = results.filter(row => row.seq != null).slice(0, limit).map(incident);
  return { ok: true, view: 'incidents', items, next_cursor: totals.snapshot ?? 0,
    next_before: results.length > limit ? items.at(-1).seq : null,
    unread_count: totals.outstanding ?? 0, unread_incidents: totals.pending ?? 0 };
}

// La référence est la dernière occurrence affichée. Les lectures ne concernent
// que ce dossier jusqu'à cette occurrence incluse, y compris si une nouvelle
// alerte est insérée pendant que le propriétaire consulte son historique.
async function members(db) {
  return `${await projection(db)}, members AS (
    SELECT e.event_id, e.seq FROM events e JOIN events ref
      ON ref.event_id=? AND ref.mac=e.mac AND ref.cause=e.cause AND e.seq<=ref.seq
  )`;
}

export async function incidentHistory(db, actor, id, before, limit) {
  const { results } = await db.prepare(`${await members(db)}
    SELECT e.seq,e.event_id,e.type,e.created_at,e.title,e.message,e.url,r.read_at
    FROM members m JOIN panel_alert_events e ON m.seq=e.seq
    LEFT JOIN panel_alert_reads r ON r.event_id=e.event_id AND r.actor_id=?
    WHERE m.seq<? ORDER BY m.seq DESC LIMIT ?`).bind(id, actor, before, limit + 1).all();
  const items = results.slice(0, limit).map(publicEvent);
  return { ok: true, view: 'history', items, next_before: results.length > limit ? items.at(-1).seq : null };
}

export async function markIncidentRead(db, actor, id, now) {
  // INSERT OR IGNORE sans mise à jour des lectures précédentes. Placer le WITH
  // après INSERT pour conserver meta.changes avec les adaptateurs SQLite/D1.
  const result = await db.prepare(`INSERT INTO panel_alert_reads(actor_id,event_id,read_at)
    ${await members(db)} SELECT ?,event_id,? FROM members WHERE 1
    ON CONFLICT(actor_id,event_id) DO NOTHING`).bind(id, actor, now).run();
  return { ok: true, updated: result.meta.changes };
}
