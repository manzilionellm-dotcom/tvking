// =========================================================
//  Base D1 FICTIVE pour les contrôles de revue (jamais la production)
// =========================================================
//  D1 est une base SQLite : on la reproduit avec node:sqlite, à partir du
//  schéma et des migrations du dépôt, dans un fichier temporaire. Les seules
//  données sont inventées : un revendeur, un client et une MAC de test.
//  Utilisé par le test des 13 entrées et par le serveur local du parcours
//  navigateur. Aucun secret réel : la clé de signature est inventée ici.
// =========================================================
import { createHmac } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import { join } from 'node:path';
import { DatabaseSync } from 'node:sqlite';

export const FICTIVE_SECRET = 'secret-fictif-du-test-atlas';
export const FICTIVE_MAC = 'MK:00:00:00:00:A1';
export const FICTIVE_RESELLER = 'rs_fictif';

const here = new URL('.', import.meta.url).pathname;

/// Ouvre (ou crée) la base fictive. `seed` = schéma, migrations et données.
export function openFictiveDb(file, { seed = false } = {}) {
  const sqlite = new DatabaseSync(file);
  if (!seed) return sqlite;
  sqlite.exec(readFileSync(join(here, 'schema.sql'), 'utf8'));
  for (const name of readdirSync(join(here, 'migrations')).sort()) {
    try { sqlite.exec(readFileSync(join(here, 'migrations', name), 'utf8')); }
    catch (error) {
      // Migration déjà couverte par schema.sql : ignorée, comme sur une
      // base D1 déjà migrée.
      if (!/duplicate column|already exists/i.test(String(error))) throw error;
    }
  }
  const now = Date.now();
  sqlite.exec(`
    INSERT OR IGNORE INTO resellers (id, email, password_hash, name, credit_balance, status, created_at)
      VALUES ('${FICTIVE_RESELLER}', 'revendeur@fictif.test', 'empreinte-fictive', 'Revendeur fictif', 5, 'active', ${now});
    INSERT OR IGNORE INTO customers (id, name, created_at, updated_at)
      VALUES ('cus_fictif', 'Client fictif', ${now}, ${now});
    INSERT OR IGNORE INTO devices (id, customer_id, mac, reseller_id, first_seen_at, last_seen_at)
      VALUES ('dev_fictif', 'cus_fictif', '${FICTIVE_MAC}', NULL, ${now}, ${now});
    -- Copie locale uniquement : le serveur semé par la migration 007 reçoit une
    -- adresse fictive pour que les captures n'affichent aucun DNS réel.
    -- La migration et la base de production ne sont pas modifiées.
    UPDATE default_servers SET url = 'https://dns-fictif.exemple.test'
      WHERE id = 'srv_default_1';
  `);
  return sqlite;
}

// D1 convertit les booléens en 0/1 et refuse undefined.
const value = (v) => (v === undefined ? null : typeof v === 'boolean' ? Number(v) : v);

/// Enveloppe node:sqlite avec la petite API D1 utilisée par le Worker.
export function d1(sqlite) {
  const statement = (sql, args = []) => ({
    bind: (...next) => statement(sql, next.map(value)),
    async all() { return { results: sqlite.prepare(sql).all(...args), success: true, meta: {} }; },
    async first(column) {
      const row = sqlite.prepare(sql).get(...args) ?? null;
      return column && row ? row[column] : row;
    },
    async run() {
      const r = sqlite.prepare(sql).run(...args);
      return { success: true, meta: { changes: Number(r.changes), last_row_id: Number(r.lastInsertRowid) } };
    },
    async raw() { return sqlite.prepare(sql).all(...args).map(Object.values); },
  });
  return {
    prepare: (sql) => statement(sql),
    async batch(list) { const out = []; for (const s of list) out.push(await s.run()); return out; },
    async exec(sql) { sqlite.exec(sql); return { count: 1 }; },
  };
}

/// Jeton de session fictif, signé avec la clé inventée ci-dessus.
export function fictiveToken(role, sub = role === 'reseller' ? FICTIVE_RESELLER : '1', seconds = 3600) {
  const data = [{ alg: 'HS256', typ: 'JWT' }, { sub, role, exp: Math.floor(Date.now() / 1000) + seconds }]
    .map(x => Buffer.from(JSON.stringify(x)).toString('base64url')).join('.');
  return data + '.' + createHmac('sha256', FICTIVE_SECRET).update(data).digest('base64url');
}
