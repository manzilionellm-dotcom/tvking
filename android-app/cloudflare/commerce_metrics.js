// Lectures de pilotage. Aucune de ces fonctions n'écrit de droit ni de paiement.
import { epochSql } from './page_query.js';

const DAY = 86400000;
const END = epochSql('l.expires_at');

// Alias SQL fixe « l », une date de référence liée par l'appelant. Le statut
// administratif reste prioritaire, y compris si une date future subsiste.
export const LICENSE_STATE = `CASE
  WHEN l.status <> 'active' THEN l.status
  WHEN l.expires_at IS NULL THEN CASE WHEN l.plan LIKE 'trial%' THEN 'inactive' ELSE 'active' END
  WHEN typeof(l.expires_at) <> 'integer' THEN 'unknown'
  WHEN ${END} > ? THEN 'active' ELSE 'expired' END`;

// Les inscriptions techniques réservent une fiche inactive à échéance zéro.
// La création d'une fiche hors essai ne mesure ni la conversion ni une vente.
export const NON_TRIAL = `l.plan NOT LIKE 'trial%' AND TRIM(l.plan) <> ''
  AND NOT (l.plan = 'custom' AND l.status='inactive' AND l.expires_at IS 0)`;

export async function licenseCounters(db, now, resellerId = null) {
  // Une seule lecture pour obtenir des sous-totaux cohérents. Les échéances
  // comptent les essais et les autres licences, avec leur ventilation séparée.
  const row = await db.prepare(`WITH records AS (
    SELECT ${LICENSE_STATE} AS state, ${END} AS expiry, l.plan LIKE 'trial%' AS trial,
           ${NON_TRIAL} AS regular
    FROM licenses l ${resellerId === null ? '' : 'WHERE l.reseller_id = ?'})
    SELECT COUNT(*) AS licenses,
      COUNT(*) FILTER (WHERE state='active') AS active_licenses,
      COUNT(*) FILTER (WHERE state='expired') AS expired_licenses,
      COUNT(*) FILTER (WHERE state='active' AND trial) AS active_trials,
      COUNT(*) FILTER (WHERE state='expired' AND trial) AS expired_trials,
      COUNT(*) FILTER (WHERE state='active' AND regular) AS active_non_trial,
      COUNT(*) FILTER (WHERE state='expired' AND regular) AS expired_non_trial,
      COUNT(*) FILTER (WHERE state='active' AND expiry <= ?) AS expiring_7d,
      COUNT(*) FILTER (WHERE state='active' AND trial AND expiry <= ?) AS trials_expiring_7d
    FROM records`).bind(now, ...(resellerId === null ? [] : [resellerId]),
      now + 7 * DAY, now + 7 * DAY).first();
  return row ?? {
    licenses: null, active_licenses: null, expired_licenses: null, expiring_7d: null,
    active_trials: null, expired_trials: null, active_non_trial: null, expired_non_trial: null,
    trials_expiring_7d: null, license_counts_unavailable: true,
  };
}

// Les deux tables existent selon les modules installés. On ne crée rien sur
// une ancienne base. Aucun nom de table ne provient de la requête HTTP.
const ORDER_TABLES = ['novatube4k_purchase_orders', 'emotiontv_purchase_orders'];
async function orderSource(db) {
  const { results } = await db.prepare(
    "SELECT name FROM sqlite_master WHERE type='table' AND name IN (?,?)"
  ).bind(...ORDER_TABLES).all();
  const names = ORDER_TABLES.filter(name => results.some(r => r.name === name));
  return names.map(name =>
    `SELECT id, payment_intent, state, live_mode, amount_minor, currency, ${epochSql('paid_at')} AS paid
       FROM ${name} WHERE payment_intent IS NOT NULL OR state IN ('paid','review')`
  ).join(' UNION ALL ') || 'SELECT NULL AS id, NULL AS payment_intent, NULL AS state, NULL AS live_mode, NULL AS amount_minor, NULL AS currency, NULL AS paid WHERE 0';
}

// Rapport des encaissements enregistrés. La référence externe doit être
// unique, y compris face à un remboursement ou à un doublon hors période.
// Les commandes Stripe Atlas exigent aussi le rapprochement avec la commande
// réelle. Un conflit d'activation (review) n'annule pas l'encaissement.
export async function paymentMetrics(db, now) {
  const since = now - 30 * DAY;
  try {
    const source = await orderSource(db);
    const { results } = await db.prepare(`
      WITH order_records AS (${source}), orders AS (
        SELECT payment_intent, COUNT(*) AS hits, MIN(id) AS id, MIN(state) AS state,
          MIN(live_mode) AS live_mode, MIN(amount_minor) AS amount_minor, MIN(currency) AS currency,
          MIN(paid) AS paid FROM order_records GROUP BY payment_intent
      ),
      ledger AS (
        SELECT p.id, p.status, p.amount_cents, UPPER(TRIM(p.currency)) AS currency,
          p.license_id, p.gateway, p.gateway_payment_id AS ref, ${epochSql('p.paid_at')} AS paid,
          CASE WHEN json_valid(p.metadata_json) THEN json_extract(p.metadata_json,'$.order_id') END AS order_id,
          COUNT(*) OVER (PARTITION BY p.gateway, p.gateway_payment_id) AS copies
        FROM payments p WHERE p.gateway <> 'reseller_credit'
      ), reconciled AS (
        SELECT p.*, o.id AS matched, o.state AS fulfillment,
        CASE
          WHEN o.hits>1 THEN 'unresolved'
          WHEN o.live_mode=0 THEN 'test'
          WHEN p.copies<>1 OR TRIM(COALESCE(p.ref,''))='' OR TRIM(p.gateway)=''
            OR typeof(p.paid)<>'integer' OR p.paid<=0 OR p.paid>?
            OR typeof(p.amount_cents)<>'integer' OR p.amount_cents<=0
            OR p.currency NOT GLOB '[A-Z][A-Z][A-Z]' THEN 'unresolved'
          WHEN p.order_id IS NOT NULL AND p.gateway='stripe' AND o.id IS NULL THEN 'unresolved'
          WHEN o.id IS NOT NULL AND (o.live_mode<>1 OR o.state NOT IN ('paid','review')
            OR o.amount_minor<>p.amount_cents OR UPPER(o.currency)<>p.currency
            OR o.paid IS NOT p.paid OR o.id IS NOT p.order_id) THEN 'unresolved'
          ELSE 'confirmed' END AS result
        FROM ledger p LEFT JOIN orders o ON p.gateway='stripe' AND o.payment_intent=p.ref
        WHERE p.status='succeeded'
      ), period AS (
        SELECT * FROM reconciled WHERE paid>? OR paid IS NULL OR paid<=0
      ), valid AS (
        SELECT * FROM period WHERE result='confirmed'
      ), linked AS (
        SELECT l.id, ${LICENSE_STATE} AS state, ${epochSql('l.created_at')} AS created
        FROM licenses l WHERE ${NON_TRIAL} AND l.id IN (
          SELECT license_id FROM reconciled WHERE result='confirmed' AND COALESCE(fulfillment,'') <> 'review')
      )
      SELECT 'currencies' AS kind, currency, COUNT(*) AS n, SUM(amount_cents) AS cents
        FROM valid GROUP BY currency
      UNION ALL SELECT 'unresolved', NULL, COUNT(*), 0 FROM period WHERE result='unresolved'
      UNION ALL SELECT 'test', NULL, COUNT(*), 0 FROM period WHERE result='test'
      UNION ALL SELECT 'matched', NULL, COUNT(*), 0 FROM valid WHERE matched IS NOT NULL
      UNION ALL SELECT 'review', NULL, COUNT(*), 0 FROM valid WHERE fulfillment='review'
      UNION ALL SELECT 'unmatched', NULL, COUNT(*), 0 FROM order_records o
        WHERE o.live_mode=1 AND o.state IN ('paid','review') AND (o.paid>? OR o.paid IS NULL)
        AND NOT EXISTS (SELECT 1 FROM valid v WHERE v.matched=o.id AND v.ref=o.payment_intent)
      UNION ALL SELECT 'active', NULL, COUNT(*), 0 FROM linked WHERE state='active'
      UNION ALL SELECT 'expired', NULL, COUNT(*), 0 FROM linked WHERE state='expired'
      UNION ALL SELECT 'new', NULL, COUNT(*), 0 FROM linked WHERE created>? AND created<=?
    `).bind(now, since, now, since, since, now).all();
    const counts = Object.fromEntries(results.map(r => [r.kind, r.n]));
    const totals = results.filter(r => r.kind === 'currencies')
      .map(r => ({ currency: r.currency, count: r.n, cents: r.cents }))
      .sort((a,b) => a.currency.localeCompare(b.currency));
    if (!Number.isSafeInteger(counts.unresolved) || totals.some(r => !Number.isSafeInteger(r.cents))) {
      throw new Error('invalid_payment_totals');
    }
    return {
      available: true, since, until: now, by_currency: totals,
      confirmed: totals.reduce((sum,r) => sum + r.count, 0),
      unresolved: counts.unresolved, excluded_test: counts.test, matched_orders: counts.matched,
      unmatched_orders: counts.unmatched, fulfillment_review: counts.review,
      linked_active: counts.active, linked_expired: counts.expired, linked_new: counts.new,
    };
  } catch {
    // Une erreur SQL ne devient jamais une période commerciale à zéro.
    return { available: false, since, until: now };
  }
}
