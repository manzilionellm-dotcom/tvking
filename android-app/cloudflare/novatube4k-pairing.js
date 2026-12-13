// Configuration initiale seulement. L'installation prouve sa clé à la route
// habituelle et le propriétaire prouve sa session au panel. Les six chiffres
// désignent la demande en attente, sans donner accès à un compte ou une liste.
import { readNovatubePanelActor } from './novatube4k-panel-admin.js';
import { encryptionKeyMaterial, sealField, openField, sealSource } from './secret_box.js';
import { sourceUrlProblem } from './source_url.js';

const TTL = 600_000;
const ready = new WeakSet();
const utf8 = new TextEncoder();
const nowSql = "CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)";

async function schema(env, deps) {
  if (ready.has(env.DB)) return;
  await env.DB.batch([
    env.DB.prepare(`CREATE TABLE IF NOT EXISTS novatube4k_pairings (
      tag TEXT PRIMARY KEY, encrypted_code TEXT, device_id TEXT NOT NULL, mac TEXT NOT NULL,
      key_hash TEXT NOT NULL, expires_at INTEGER NOT NULL, used_at INTEGER,
      FOREIGN KEY (device_id) REFERENCES novatube4k_devices(device_id) ON DELETE CASCADE
    )`),
    env.DB.prepare('CREATE INDEX IF NOT EXISTS n4k_pair_device ON novatube4k_pairings(device_id, expires_at)'),
    env.DB.prepare('CREATE INDEX IF NOT EXISTS n4k_pair_expiry ON novatube4k_pairings(expires_at)'),
    env.DB.prepare(`CREATE TABLE IF NOT EXISTS novatube4k_pair_limits (
      actor TEXT PRIMARY KEY, count INTEGER NOT NULL, starts INTEGER NOT NULL)`),
    // Sur une base neuve, la table n'existe pas avant la première liste.
    env.DB.prepare(`CREATE TABLE IF NOT EXISTS device_sources (
      mac TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT, server_url TEXT, username TEXT,
      password TEXT, m3u_url TEXT, epg_url TEXT, updated_at INTEGER NOT NULL)`),
  ]);
  await deps.ensureSourcesVersion(env);
  await deps.ensureOrderTables(env);
  ready.add(env.DB);
}

// L'index de recherche est un HMAC et le code affichable est chiffré. Un
// simple hash serait énumérable hors ligne en un million de calculs.
async function codeTag(env, code) {
  const key = await crypto.subtle.importKey('raw', utf8.encode(encryptionKeyMaterial(env)),
    { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const tag = await crypto.subtle.sign('HMAC', key, utf8.encode('nova-pair-v1:' + code));
  return btoa(String.fromCharCode(...new Uint8Array(tag)));
}

function randomCode() {
  // Tirage sans biais, y compris les codes commençant par zéro.
  const word = new Uint32Array(1);
  do { crypto.getRandomValues(word); } while (word[0] >= 4294000000);
  return String(word[0] % 1000000).padStart(6, '0');
}

function reply(body, status = 200, headers = { 'Cache-Control': 'no-store, private' }) {
  return Response.json(body, { status, headers });
}

// Cette vérification protège aussi le repli historique sur KV. Aucun appel
// au fournisseur et aucune transmission de son URL dans un diagnostic.
async function legacyList(env, mac) {
  const stored = await env.KV_7MOTION?.get('client:' + mac);
  return stored && JSON.parse(stored)?.playlists?.length > 0;
}

export async function issuePairingCode(env, binding, deps) {
  const { device_id: id, device_key_hash: key, mac } = binding;
  const conflict = () => reply({ ok: false, error: 'already_configured' }, 409);
  const unavailable = () => reply({ ok: false, error: 'unavailable' }, 503);
  if (!encryptionKeyMaterial(env)) return unavailable();
  await schema(env, deps);
  if (await legacyList(env, mac)) return conflict();
  // La décision « aucune liste » est relue à l'écriture et à la restitution.
  const eligible = `FROM novatube4k_devices n
    WHERE n.device_id = ? AND n.mac = ? AND n.device_key_hash = ?
      AND NOT EXISTS (SELECT 1 FROM device_sources s WHERE s.mac = n.mac)`;
  const pending = `SELECT p.tag, p.encrypted_code, p.expires_at FROM novatube4k_pairings p
    WHERE p.device_id = ? AND p.key_hash = ? AND p.mac = ?
      AND p.used_at IS NULL AND p.expires_at > ${nowSql}`;
  for (let attempt = 0; attempt < 5; attempt++) {
    const code = randomCode();
    const [tag, ciphertext] = await Promise.all([codeTag(env, code), sealField(env, code)]);
    const now = Date.now();
    // Une seule demande active par installation, même sous double clic.
    // Les codes passés restent réservés dix minutes après expiration.
    const [, , read] = await env.DB.batch([
      env.DB.prepare('DELETE FROM novatube4k_pairings WHERE tag IN (SELECT tag FROM novatube4k_pairings WHERE expires_at < ? LIMIT 32)')
        .bind(now - TTL),
      env.DB.prepare(`INSERT INTO novatube4k_pairings (tag, encrypted_code, device_id, mac, key_hash, expires_at)
        SELECT ?, ?, n.device_id, n.mac, n.device_key_hash, ? ${eligible}
          AND NOT EXISTS (${pending}) ON CONFLICT(tag) DO NOTHING`)
        .bind(tag, ciphertext, now + TTL, id, mac, key, id, key, mac),
      env.DB.prepare(`SELECT n.device_id, p.* FROM novatube4k_devices n
        LEFT JOIN (${pending}) p ON 1
        WHERE n.device_id = ? AND n.mac = ? AND n.device_key_hash = ?
          AND NOT EXISTS (SELECT 1 FROM device_sources s WHERE s.mac = n.mac)`)
        .bind(id, key, mac, id, mac, key),
    ]);
    const active = read.results[0];
    if (!active) return conflict();
    if (!active.tag) continue; // collision avec le code d'un autre appareil
    const digits = await openField(env, active.encrypted_code);
    if (!/^\d{6}$/.test(digits) || await codeTag(env, digits) !== active.tag) return unavailable();
    const seconds = Math.ceil((active.expires_at - Date.now()) / 1000);
    if (seconds > 0) return reply({ ok: true, code: digits, expires_in: Math.min(600, seconds) });
  }
  return unavailable();
}

function validate(input) {
  if (!input || typeof input !== 'object' || Array.isArray(input)
      || Object.keys(input).some((k) => !['code', 'label', 'm3u_url'].includes(k))
      || typeof input.code !== 'string' || !/^\d{6}$/.test(input.code)
      || typeof input.m3u_url !== 'string' || (input.label != null && typeof input.label !== 'string')) return null;
  const url = input.m3u_url.trim();
  const label = input.label?.trim() || 'NovaTube';
  if (!/^https?:\/\//i.test(url) || /[\\<>]/.test(url) || sourceUrlProblem(url, 'm3u_url')
      || label.length > 80 || /[\u0000-\u001f\u007f]|https?:\/\//i.test(label)) return null;
  const parsed = new URL(url);
  if (parsed.username || parsed.password) return null;
  return { type: 'm3u', label, m3u_url: url, origin: 'panel' };
}

// Seule la session super_admin existante active la première source. Le quota
// individuel est atomique et reste valable si l'adresse IP change.
export async function handlePairingAdmin(request, env, ctx, original, deps, readBody) {
  const gate = await readNovatubePanelActor(request, env, ctx, original);
  if (gate.error) return gate.error;
  const { user, headers } = gate;
  const fail = (status, error) => reply({ ok: false, error }, status, headers);
  if (user?.role !== 'super_admin' || !user.sub) return fail(403, 'forbidden');
  if (request.method !== 'POST') return fail(405, 'method_not_allowed');
  if (!/^application\/json(?:\s*;|$)/i.test(request.headers.get('content-type') || '')) {
    return fail(400, 'invalid_request');
  }
  try {
    if (!encryptionKeyMaterial(env)) return fail(503, 'unavailable');
    const limited = () => fail(429, 'rate_limited');
    if (!await deps.rateLimitOk(env, request, 'nova-pair-owner', 12, 60_000)) return limited();
    await schema(env, deps);
    const now = Date.now();
    const quota = await env.DB.prepare(`INSERT INTO novatube4k_pair_limits (actor, count, starts) VALUES (?, 1, ?)
      ON CONFLICT(actor) DO UPDATE SET count = CASE WHEN starts <= ? THEN 1 ELSE count + 1 END,
        starts = CASE WHEN starts <= ? THEN excluded.starts ELSE starts END
      RETURNING count`).bind(user.sub, now, now - 60_000, now - 60_000).first();
    if (quota.count > 6) return limited();

    let body;
    try { body = await readBody(request, 8192); } catch { return fail(400, 'invalid_request'); }
    if (body.tooLarge) return fail(413, 'body_too_large');
    const source = validate(body.input);
    if (!source) return fail(400, 'invalid_request');
    const tag = await codeTag(env, body.input.code);
    const absent = () => fail(404, 'invalid_or_expired_code');
    const row = await env.DB.prepare(`SELECT p.device_id, p.mac,
      EXISTS (SELECT 1 FROM device_sources s WHERE s.mac = p.mac) AS occupied
      FROM novatube4k_pairings p JOIN novatube4k_devices n
        ON n.device_id = p.device_id AND n.mac = p.mac AND n.device_key_hash = p.key_hash
      WHERE p.tag = ? AND p.used_at IS NULL AND p.expires_at > ?`).bind(tag, now).first();
    if (!row) return absent();
    const { mac, device_id: id } = row;
    if (row.occupied || await legacyList(env, mac)) return fail(409, 'already_configured');
    const sealed = await sealSource(env, source);
    if (!sealed.m3u_url.startsWith('enc1.')) return fail(503, 'unavailable');
    const items = JSON.stringify([sealed]);
    const trace = crypto.randomUUID();

    // D1 sérialise chaque lot. Relire dans la transaction la clé courante, le
    // blocage, la licence et l'échéance empêche une demande devenue caduque de
    // modifier l'appareil. Un conflit d'insertion annule aussi la consommation.
    const [used, , revision] = await env.DB.batch([
      env.DB.prepare(`UPDATE novatube4k_pairings AS p SET used_at = ?, encrypted_code = NULL
        WHERE tag = ? AND device_id = ? AND mac = ? AND used_at IS NULL AND expires_at > ${nowSql}
        AND EXISTS (SELECT 1 FROM novatube4k_devices n
          JOIN devices d ON d.id = n.device_id AND d.mac = n.mac
          JOIN apps a ON a.id = 'app_novatube4k' AND a.package_name = 'com.manthefew' AND a.is_active = 1
          JOIN licenses l ON l.app_id = a.id AND l.device_id = d.id AND l.customer_id = d.customer_id
          WHERE n.mac = p.mac AND n.device_id = p.device_id AND n.device_key_hash = p.key_hash
            AND coalesce(d.block_status, 'active') = 'active' AND l.status = 'active'
            AND (l.expires_at > ${nowSql} OR (l.expires_at IS NULL AND l.plan = 'lifetime')))`)
        .bind(now, tag, id, mac),
      env.DB.prepare(`INSERT INTO device_sources (mac, type, label, m3u_url, sources_json, origin, updated_at, version)
        SELECT ?, 'm3u', ?, ?, ?, 'panel', ?, 1 WHERE changes() = 1`)
        .bind(mac, sealed.label, sealed.m3u_url, items, now),
      env.DB.prepare(`INSERT INTO source_revisions
          (mac, rev, state, panel_json, item_count, hosts, trace_id, actor_type, actor_id,
           validated_at, published_at, created_at)
        SELECT ?, COALESCE((SELECT MAX(rev) FROM source_revisions WHERE mac = ?), 0) + 1,
          'published', ?, 1, '[]', ?, 'admin', ?, ?, ?, ? WHERE changes() = 1 RETURNING rev`)
        .bind(mac, mac, items, trace, user.sub, now, now, now),
      env.DB.prepare(`INSERT INTO audit_logs (id, actor_type, actor_id, action, target_type, target_id,
          after_json, created_at)
        SELECT ?, 'admin', ?, 'novatube.pair', 'device', ?, ?, ? WHERE changes() = 1`)
        .bind('aud_' + trace, user.sub, id, JSON.stringify({ type: 'm3u', count: 1 }), now),
    ]);
    if (used.meta.changes !== 1) {
      const current = await env.DB.prepare(`SELECT 1 AS pending FROM novatube4k_pairings
        WHERE tag = ? AND used_at IS NULL AND expires_at > ${nowSql}`).bind(tag).first();
      return current ? fail(422, 'inactive_license') : absent();
    }
    const rev = revision.results[0].rev;
    // Un réveil raté ne retire pas la liste. La box relit aussi /state.
    try { await deps.notifyBox(env, mac, 'source', { configRev: rev, traceId: trace }); } catch { /* déjà publiée */ }
    return reply({ ok: true, activated: true, source_rev: rev }, 200, headers);
  } catch (e) {
    if (/UNIQUE constraint failed: device_sources\.mac/i.test(String(e?.message))) return fail(409, 'already_configured');
    return fail(503, 'unavailable');
  }
}
