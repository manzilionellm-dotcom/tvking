import type { Insights, License, StatsOverview } from './api';

/// Les anciennes versions additionnent toutes les devises dans un seul
/// champ EUR. Attendre la ventilation du serveur avant d'afficher un montant.
export function paymentLabel(stats: StatsOverview, format: (cents: number, currency: string) => string) {
  const report = stats.payments_30d;
  if (!report?.available || !Array.isArray(report.by_currency)) return '—';
  const rows = report.by_currency;
  if (rows.some(row => !Number.isSafeInteger(row.cents) || row.cents < 1 ||
      !Number.isSafeInteger(row.count) || row.count < 1 || !/^[A-Z]{3}$/.test(row.currency)) ||
      rows.reduce((n, row) => n + row.count, 0) !== report.confirmed) return '—';
  const partial = report.unresolved > 0 || report.unmatched_orders > 0;
  if (!rows.length) return partial ? '—' : '0';
  return rows.map(row => format(row.cents, row.currency)).join(' · ') + (partial ? ' ⚠' : '');
}

/// Le total exact est indépendant des 200 premières lignes d'export.
export function expiryCount(m: Insights['money']) {
  if (m.expiring7d !== undefined) return String(m.expiring7d);
  return m.expiring.length >= 200 ? '≥ 200' : String(m.expiring.length);
}

export function commerceNote(m: Insights['money']) {
  const p = m.payments30;
  const trials = m.activeTrials == null ? '' : `${m.activeTrials} essais actifs. `;
  const credits = m.resellerActivations30 == null || m.resellerRenewals30 == null
    ? 'Crédits indisponibles.'
    : `Crédits sur 30 j, ${m.resellerActivations30} activation(s) et ${m.resellerRenewals30} renouvellement(s).`;
  const payments = p?.available
    ? `${p.confirmed} paiement(s) confirmé(s) sur 30 j.` +
      (p.unresolved || p.unmatched_orders
        ? ` À vérifier, ${p.unresolved} paiement(s) et ${p.unmatched_orders} commande(s) sans rapprochement.` : '') +
      (p.fulfillment_review ? ` ${p.fulfillment_review} activation(s) à vérifier.` : '')
    : 'Paiements non vérifiables.';
  return trials + credits + ' ' + payments;
}

export function licenseDate(l: License, phrase: (expires: number | null) => string, format: (date: number) => string) {
  if (!l.expires_at) return l.status === 'active' && l.plan === 'lifetime' && l.expires_at === null
    ? 'À vie' : '—';
  // La date brute reste utile sans contredire un statut explicite.
  return l.status === 'active' ? phrase(l.expires_at) : format(l.expires_at);
}

export function licenseLabel(l: License) {
  if (l.status === 'inactive') return 'Inactive';
  if (l.status === 'unknown') return 'À vérifier';
  if (l.status === 'expired' && l.stored_status === 'active') return 'Échéance passée';
  if (l.status === 'active' && /^trial/i.test(l.plan)) return 'Essai actif';
  return undefined;
}
