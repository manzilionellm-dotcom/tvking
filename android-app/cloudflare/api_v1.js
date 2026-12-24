import { policySchema, getPolicy, savePolicy, parsePolicy } from './reseller_policy.js';
import { strongPassword, digest, securitySchema, createSession, sessionCookie, sessionValid, refreshSession, revokeSessions, revokeSession, factorStatus, startFactor, confirmFactor, verifyFactor, disableFactor, validateWriteBody } from './account_security.js';
import {
  trialEnforcementOn,
  describeAccess,
  configuredTrialDays,
  TRIAL_DAYS,
  ensureTrialAnchorTable,
  trialWindow,
  rememberTrialStart,
  parseExtendDays,
  nextTrialEnd,
  readExtendedUntil,
} from './trial_access.js';

// =========================================================
//  api_v1.js — App Licensing Platform REST API v1
// =========================================================
import {
  coerceSourceList,
  markSourcesCleared,
  clearSourceTombstone,
} from './linkage.js';
import { notifyBox } from './box_channel.js';
import { readInsights } from './insights.js';
import { isBlackboxMac, markBlackBoxAsked, readBlackBox } from './blackbox_journal.js';
//  Importe depuis worker.js pour servir le namespace /api/v1/*.
//  Coexiste avec les anciens endpoints /admin/* et /api/* qui
//  continuent de fonctionner pour ne pas casser les apps mobiles
//  deployees.
//
//  ENDPOINTS exposes ici (Phase 1.A) :
//
//    Auth
//      POST   /api/v1/auth/login            { email, password } → { token }
//      GET    /api/v1/auth/me               (header Authorization)
//
//    Dashboard (super_admin / admin)
//      GET    /api/v1/stats/overview        compteurs globaux
//
//    Apps (super_admin only ; admin = read)
//      GET    /api/v1/apps
//      POST   /api/v1/apps                   creer une app sans toucher au code
//      GET    /api/v1/apps/:id
//      PATCH  /api/v1/apps/:id
//      DELETE /api/v1/apps/:id
//
//    Customers
//      GET    /api/v1/customers
//      POST   /api/v1/customers
//      GET    /api/v1/customers/:id
//      PATCH  /api/v1/customers/:id
//
//    Devices
//      GET    /api/v1/devices
//      GET    /api/v1/customers/:id/devices
//      POST   /api/v1/devices                { customer_id, mac, label }
//
//    Licenses (le coeur du systeme)
//      GET    /api/v1/licenses
//      POST   /api/v1/licenses               creer une license avec duree
//      POST   /api/v1/licenses/:id/renew     prolonger une license
//      PATCH  /api/v1/licenses/:id           mise a jour statut, plan, etc.
//
//    Playlists
//      GET    /api/v1/licenses/:id/playlist
//      PUT    /api/v1/licenses/:id/playlist  push Xtream/M3U
//
//  AUTH :
//    Tout endpoint /api/v1/* (sauf /auth/login) exige un header
//    `Authorization: Bearer <jwt>` valide. Le JWT est signe HMAC
//    via env.ADMIN_SECRET (re-utilise comme cle de signature
//    pour ne pas multiplier les secrets).
//
//  Reponses :
//    Tout en JSON. Les erreurs ont la forme :
//      { error: "code_machine", message: "Explication humaine" }
//    avec un statut HTTP coherent.
//
//  Phase 1.A se limite au super_admin role. Resellers et
//  customers viendront en Phase 3 et 5 respectivement.
// =========================================================
import { httpUrlError, sourceTextProblem, sourceUrlProblem } from './source_url.js';
import {
  latencyStats, listOrders, revisionPanelJson, revisionView, effectiveState,
} from './box_orders.js';
import { casWriteSources, ensureSourcesVersion } from './device_sources_store.js';
import { openSource, openSourceList, sealSource } from './secret_box.js';

import {
  parsePageQuery,
  pageEnvelope,
  epochSql,
  epochMs,
  liveLicenseStatus,
  num,
  redact,
  safeRoute,
} from './page_query.js';

// ---------------------------------------------------------
//  Helpers reponse
// ---------------------------------------------------------
//  Le `*` ci-dessous est retiré par applyCors : seule une origine
//  de panel connue (ou PANEL_ORIGINS) reçoit Access-Control-Allow-Origin.
//  Sans origine (app native, curl), on n'envoie pas le header.

const JSON_HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'Access-Control-Allow-Origin': '*',
  // X-Request-Id, X-Client-Sent-At, Idempotency-Key : envoyés par le panel
  // à chaque écriture depuis le 06/10/2026 (suivi et anti double débit).
  // Absents ici, le navigateur bloquait la requête : « Connexion
  // impossible » sur toute modification (cors_panel.test.mjs).
  'Access-Control-Allow-Headers': 'Authorization, X-Admin-Secret, Content-Type, X-Request-Id, X-Client-Sent-At, Idempotency-Key',
  'Access-Control-Allow-Methods':
    'GET, POST, PUT, PATCH, DELETE, OPTIONS',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
};

const PANEL_ORIGINS = new Set([
  'https://atlas-console-k7q2.vercel.app',
]);

export function originAllowed(origin, env) {
  if (!origin) return false;
  if (PANEL_ORIGINS.has(origin)) return true;
  const extra = String((env && env.PANEL_ORIGINS) || '');
  return extra.split(',').map((s) => s.trim()).filter(Boolean).includes(origin);
}

function applyCors(request, env, res) {
  const headers = new Headers(res.headers);
  headers.delete('access-control-allow-origin');
  const origin = request.headers.get('Origin');
  if (originAllowed(origin, env)) {
    headers.set('Access-Control-Allow-Origin', origin);
    headers.set('Vary', 'Origin');
    headers.set('Access-Control-Allow-Credentials', 'true');
  }
  return new Response(res.body, {
    status: res.status,
    statusText: res.statusText,
    headers,
  });
}

function jsonResp(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: JSON_HEADERS,
  });
}

function errResp(code, message, status = 400) {
  return jsonResp({ error: code, message }, status);
}

// ---------------------------------------------------------
//  Limitation de débit (anti-brute-force) — par IP, via D1
// ---------------------------------------------------------
//  Compte les tentatives par IP sur une fenêtre glissante. Au-delà du
//  seuil → 429. Sur succès on remet à zéro. Fail-OPEN : si la base est
//  indisponible, on NE bloque jamais un utilisateur légitime (la
//  sécurité ne doit pas casser le service).
async function ensureRateLimitTable(env) {
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS rate_limits (k TEXT PRIMARY KEY, '
    + 'count INTEGER NOT NULL, window_start INTEGER NOT NULL)',
  ).run();
}
function clientIp(request) {
  return request.headers.get('CF-Connecting-IP')
    || request.headers.get('X-Forwarded-For')
    || 'unknown';
}
/// true = tentative AUTORISÉE ; false = bloquée (429).
async function rateLimitHit(env, request, bucket, maxAttempts, windowMs) {
  try {
    await ensureRateLimitTable(env);
    const k = `${bucket}:${clientIp(request)}`;
    const now = Date.now();
    const row = await env.DB.prepare(
      'INSERT INTO rate_limits (k, count, window_start) VALUES (?, 1, ?) '
      + 'ON CONFLICT(k) DO UPDATE SET count = CASE WHEN window_start <= ? THEN 1 ELSE count + 1 END, '
      + 'window_start = CASE WHEN window_start <= ? THEN excluded.window_start ELSE window_start END RETURNING count'
    ).bind(k, now, now - windowMs, now - windowMs).first();
    return !!row && row.count <= maxAttempts;
  } catch (_) {
    return false; // authentication rate limit fails closed
  }
}
/// Remet le compteur à zéro après une réussite (login OK).
async function rateLimitReset(env, request, bucket) {
  try {
    await env.DB.prepare('DELETE FROM rate_limits WHERE k = ?')
      .bind(`${bucket}:${clientIp(request)}`).run();
  } catch (_) { /* best-effort */ }
}

// ---------------------------------------------------------
//  Helpers crypto (JWT, password hash, AES-GCM)
// ---------------------------------------------------------
//  On utilise Web Crypto natif (disponible dans Workers) — pas
//  de dependance npm. JWT signed HS256 via env.ADMIN_SECRET.

function b64url(bytes) {
  return btoa(String.fromCharCode(...new Uint8Array(bytes)))
    .replace(/=+$/, '')
    .replace(/\+/g, '-')
    .replace(/\//g, '_');
}

function b64urlDecode(s) {
  s = s.replace(/-/g, '+').replace(/_/g, '/');
  while (s.length % 4) s += '=';
  const raw = atob(s);
  const arr = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) arr[i] = raw.charCodeAt(i);
  return arr;
}

async function hmacSha256(secret, msg) {
  const key = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const sig = await crypto.subtle.sign(
    'HMAC',
    key,
    new TextEncoder().encode(msg),
  );
  return new Uint8Array(sig);
}

async function signJwt(payload, secret, expMinutes = 15) {
  const header = { alg: 'HS256', typ: 'JWT' };
  const now = Math.floor(Date.now() / 1000);
  const claims = {
    ...payload,
    iat: now,
    iat_ms: Date.now(),
    exp: now + expMinutes * 60,
  };
  const h = b64url(new TextEncoder().encode(JSON.stringify(header)));
  const p = b64url(new TextEncoder().encode(JSON.stringify(claims)));
  const sig = b64url(await hmacSha256(secret, `${h}.${p}`));
  return `${h}.${p}.${sig}`;
}

/// Comparaison indépendante du contenu (la longueur d'une signature
/// HS256 est fixe ; on ne sort pas dès le premier octet différent).
function safeEqual(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const len = Math.max(a.length, b.length);
  let diff = a.length === b.length ? 0 : 1;
  for (let i = 0; i < len; i++) {
    const ca = i < a.length ? a.charCodeAt(i) : 0;
    const cb = i < b.length ? b.charCodeAt(i) : 0;
    diff |= ca ^ cb;
  }
  return diff === 0;
}

/// Secret de signature. Refuse le vide et les valeurs de repli qui
/// étaient écrites en dur (`dev-secret`, `change-me`).
function authSecret(env) {
  const s = String((env && env.ADMIN_SECRET) || '').trim();
  if (!s || s === 'dev-secret' || s === 'change-me') return null;
  return s;
}

async function ensurePasswordChangedColumn(env, table) {
  if (table !== 'admin_users' && table !== 'resellers') return;
  try {
    await env.DB.prepare(
      `ALTER TABLE ${table} ADD COLUMN password_changed_at INTEGER`,
    ).run();
  } catch (_) { /* colonne déjà présente */ }
}

async function verifyJwt(token, secret) {
  try {
    const pieces = token.split('.');
    if (pieces.length !== 3) return null;
    const [h, p, s] = pieces;
    if (!h || !p || !s) return null;
    const header = JSON.parse(new TextDecoder().decode(b64urlDecode(h)));
    if (!header || header.alg !== 'HS256') return null;
    const expectedSig = b64url(await hmacSha256(secret, `${h}.${p}`));
    if (!safeEqual(s, expectedSig)) return null;
    const claims = JSON.parse(
      new TextDecoder().decode(b64urlDecode(p)),
    );
    const now = Math.floor(Date.now() / 1000);
    if (!Number.isFinite(claims.exp) || claims.exp <= now || typeof claims.sub !== 'string') return null;
    return claims;
  } catch (_) {
    return null;
  }
}

/// Hash de mot de passe via PBKDF2-SHA256 100k iterations + salt
/// 16 bytes. Format stocke : "pbkdf2$100000$<saltB64>$<hashB64>".
/// Suffisant pour un usage admin interne ; pas Argon2 mais pas
/// de dependance npm.
async function hashPassword(plain) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const keyMat = await crypto.subtle.importKey(
    'raw',
    new TextEncoder().encode(plain),
    { name: 'PBKDF2' },
    false,
    ['deriveBits'],
  );
  const bits = await crypto.subtle.deriveBits(
    { name: 'PBKDF2', salt, iterations: 100000, hash: 'SHA-256' },
    keyMat,
    256,
  );
  return `pbkdf2$100000$${b64url(salt)}$${b64url(bits)}`;
}

async function verifyPassword(plain, stored) {
  try {
    const [algo, iter, saltB64, hashB64] = stored.split('$');
    if (algo !== 'pbkdf2') return false;
    const salt = b64urlDecode(saltB64);
    const keyMat = await crypto.subtle.importKey(
      'raw',
      new TextEncoder().encode(plain),
      { name: 'PBKDF2' },
      false,
      ['deriveBits'],
    );
    const bits = await crypto.subtle.deriveBits(
      {
        name: 'PBKDF2',
        salt,
        iterations: Number(iter),
        hash: 'SHA-256',
      },
      keyMat,
      256,
    );
    return b64url(bits) === hashB64;
  } catch (_) {
    return false;
  }
}

// ---------------------------------------------------------
//  ID generation (ULID-like : timestamp ms + random)
// ---------------------------------------------------------
function genId(prefix) {
  const ts = Date.now().toString(36).padStart(8, '0');
  const rand = Array.from(crypto.getRandomValues(new Uint8Array(8)))
    .map((b) => (b % 36).toString(36))
    .join('');
  return `${prefix}_${ts}${rand}`;
}

// ---------------------------------------------------------
//  Auth middleware
// ---------------------------------------------------------
/// Hash factice (PBKDF2 réel) pour que « utilisateur inconnu » coûte
/// le même temps que « mauvais mot de passe ». Ce n'est pas un secret.
const DUMMY_PASSWORD_HASH =
  'pbkdf2$100000$kFBE63yLabFQ6rL-K2epjA$UPY1WDxzSdMhJRQS8N2InJq65Q00rcYjO2bGkl9xRzM';

/// true si le jeton a été émis avant le dernier changement de mot de passe.
function tokenStale(row, claims) {
  const changed = Number(row && row.password_changed_at) || 0;
  if (!changed || !claims || !claims.iat) return false;
  // Écriture en secondes. Un résidu en millisecondes (> 1e12) est compris.
  if (changed > 1e12) return changed > (claims.iat_ms || claims.iat * 1000);
  return claims.iat < changed;
}

async function readAdminActor(env, id) {
  try {
    return await env.DB.prepare(
      'SELECT id, email, name, role, is_active, password_changed_at FROM admin_users WHERE id = ?',
    ).bind(id).first();
  } catch (_) {
    return await env.DB.prepare(
      'SELECT id, email, name, role, is_active FROM admin_users WHERE id = ?',
    ).bind(id).first();
  }
}

async function readResellerActor(env, id) {
  try {
    return await env.DB.prepare(
      'SELECT id, email, name, status, level, permissions, password_changed_at FROM resellers WHERE id = ?',
    ).bind(id).first();
  } catch (_) {
    return await env.DB.prepare(
      'SELECT id, email, name, status, level, permissions FROM resellers WHERE id = ?',
    ).bind(id).first();
  }
}

/// Recharge le rôle, le statut et les droits depuis la base. Le JWT
/// ne fait pas foi tout seul : un compte suspendu ou un mot de passe
/// changé perd l'accès sans attendre les 7 jours du jeton.
async function hydrateActor(env, claims) {
  if (!claims || !claims.sub || !await sessionValid(env, claims)) return null;
  if (claims.role === 'reseller') {
    const row = await readResellerActor(env, claims.sub);
    if (!row || row.status !== 'active') return null;
    if (tokenStale(row, claims)) return null;
    const level = row.level || 'basique';
    return {
      sub: row.id,
      sid: claims.sid,
      email: row.email,
      role: 'reseller',
      name: row.name,
      level,
      permissions: resellerPerms(row.permissions, level),
    };
  }
  const row = await readAdminActor(env, claims.sub);
  if (!row || !row.is_active) return null;
  if (tokenStale(row, claims)) return null;
  return {
    sub: row.id,
    sid: claims.sid,
    email: row.email,
    role: row.role,
    name: row.name,
  };
}

/// Jeton brut (query du WebSocket : le navigateur ne pose pas
/// Authorization). Même vérifications que requireAuth.
export async function panelActorFromToken(env, token) {
  const secret = authSecret(env);
  if (!secret || !token) return null;
  const claims = await verifyJwt(String(token), secret);
  if (!claims) return null;
  const user = await hydrateActor(env, claims);
  return user ? { ...user, exp: claims.exp * 1000 } : null;
}

async function requireAuth(request, env) {
  const secret = authSecret(env);
  if (!secret) {
    return { error: errResp('auth_unconfigured', 'Authentification indisponible.', 503) };
  }
  const auth = request.headers.get('Authorization') || '';
  const m = auth.match(/^Bearer\s+(.+)$/i);
  if (!m) return { error: errResp('no_auth', 'Missing Authorization header', 401) };
  const claims = await verifyJwt(m[1], secret);
  if (!claims) return { error: errResp('bad_token', 'Invalid or expired token', 401) };
  const user = await hydrateActor(env, claims);
  if (!user) return { error: errResp('bad_token', 'Invalid or expired token', 401) };
  return { user };
}

/// Comparaison en temps constant. Secret vide = refus (instance
/// sans protection ne doit pas accepter n'importe quel en-tête).
export function adminSecretMatches(request, env) {
  const provided = request.headers.get('X-Admin-Secret') || '';
  const expected = env.ADMIN_SECRET || '';
  if (!expected || typeof provided !== 'string') return false;
  if (provided.length !== expected.length) return false;
  let diff = 0;
  for (let i = 0; i < expected.length; i++) {
    diff |= provided.charCodeAt(i) ^ expected.charCodeAt(i);
  }
  return diff === 0;
}

// ---------------------------------------------------------
//  Bootstrap : creation auto du super_admin si table vide
// ---------------------------------------------------------
//  La 1ere fois que /api/v1/auth/login est appele, si la table
//  admin_users est vide, on cree un compte avec email = "admin"
//  et password = env.ADMIN_SECRET. Permet de demarrer sans setup
//  hors-bande (l'admin se connecte avec le secret qu'il a deja).
// ----- Carnet de références : MAC activées + username(s) Xtream -----
//  Pour le support : retrouver vite quel identifiant a été mis sur quelle
//  MAC. On NE renvoie JAMAIS le mot de passe. Owner = tout ; revendeur =
//  uniquement SES appareils (cloisonnement par reseller_id).
async function handleReferencesList(request, env, user) {
  const reseller = user && user.role === 'reseller';
  const { limit, offset } = parsePageQuery(new URL(request.url), {
    defaultLimit: 100, maxLimit: 200,
  });
  try {
    const where = reseller ? 'WHERE d.reseller_id = ?' : '';
    const binds = reseller ? [user.sub] : [];
    const now = Date.now();
    const page = await pagedQuery(
      env,
      `SELECT COUNT(*) as n FROM device_sources ds
         LEFT JOIN devices d ON d.mac = ds.mac
         ${where}`,
      binds,
      `SELECT ds.mac AS mac, ds.username AS username, ds.server_url AS server_url,
              ds.sources_json AS sources_json, ds.label AS label,
              ds.updated_at AS updated_at, c.name AS customer_name,
              (SELECT l.status    FROM licenses l JOIN devices dl ON dl.id = l.device_id
                 WHERE dl.mac = ds.mac
                 ORDER BY (l.expires_at IS NULL) DESC, l.expires_at DESC LIMIT 1) AS lic_status,
              (SELECT l.expires_at FROM licenses l JOIN devices dl ON dl.id = l.device_id
                 WHERE dl.mac = ds.mac
                 ORDER BY (l.expires_at IS NULL) DESC, l.expires_at DESC LIMIT 1) AS lic_expires
       FROM device_sources ds
       LEFT JOIN devices d   ON d.mac = ds.mac
       LEFT JOIN customers c ON c.id = d.customer_id
       ${where}
       ORDER BY ds.updated_at DESC LIMIT ? OFFSET ?`,
      binds,
      limit,
      offset,
    );
    const rs = { results: page.items };
    const items = (rs.results || []).map((r) => {
      // username(s) + serveur(s) : depuis le trio (sources_json) sinon les
      // champs simples. On n'expose JAMAIS le mot de passe.
      let usernames = [];
      let servers = [];
      if (r.sources_json) {
        try {
          const arr = JSON.parse(r.sources_json) || [];
          usernames = arr.map((s) => s && s.username).filter(Boolean);
          servers = arr.map((s) => s && (s.server_url || s.server)).filter(Boolean);
        } catch (_) { /* ignore */ }
      }
      if (usernames.length === 0 && r.username) usernames = [r.username];
      if (servers.length === 0 && r.server_url) servers = [r.server_url];
      // Statut dérivé de la meilleure licence du device.
      let status = 'none';
      if (r.lic_status === 'banned') status = 'banned';
      else if (r.lic_status === 'frozen') status = 'frozen';
      else if (r.lic_status && r.lic_status !== 'active') status = 'inactive';
      else if (r.lic_status) {
        status = liveLicenseStatus(r.lic_status, r.lic_expires, now);
      }
      return {
        mac: r.mac,
        customer_name: r.customer_name || null,
        usernames,
        servers,
        status,
        label: r.label || null,
        updated_at: epochMs(r.updated_at),
      };
    });
    return jsonResp({ ...page, items });
  } catch (e) {
    const msg = String(e && e.message || e);
    // Base jamais migrée : liste vide, pas une fausse panne.
    // Toute autre erreur remonte au filet (journal + 500), sinon
    // l'admin croit qu'aucune MAC n'existe.
    if (/no such table/i.test(msg)) return jsonResp(pageEnvelope([], 0, 0, 0));
    throw e;
  }
}

// ----- Historique des modifications (lecture seule) -----
async function handleAuditLogsList(request, env) {
  const { limit, offset } = parsePageQuery(new URL(request.url));
  try {
    const page = await pagedQuery(
      env,
      'SELECT COUNT(*) as n FROM audit_logs',
      [],
      `SELECT id, actor_type, actor_id, action, target_type, target_id,
              before_json, after_json, created_at
       FROM audit_logs ORDER BY created_at DESC LIMIT ? OFFSET ?`,
      [],
      limit,
      offset,
    );
    page.items = page.items.map((row) => ({
      ...row,
      target_id: auditReference(row.target_type, row.target_id),
      before_json: readAuditFacts(row.before_json),
      after_json: readAuditFacts(row.after_json),
      created_at: epochMs(row.created_at),
    }));
    return jsonResp(page);
  } catch (e) {
    const msg = String(e && e.message || e);
    if (/no such table/i.test(msg)) return jsonResp(pageEnvelope([], 0, 0, 0));
    throw e;
  }
}

async function bootstrapSuperAdminIfNeeded(env) {
  const secret = authSecret(env);
  if (!secret) return false;
  // Filet de sécurité : si la migration schema.sql n'a jamais tourné sur
  // la base D1, la table `admin_users` n'existe pas → le SELECT plante →
  // login impossible. On la crée à l'identique du schéma au besoin.
  await env.DB.prepare(
    `CREATE TABLE IF NOT EXISTS admin_users (
       id TEXT PRIMARY KEY,
       email TEXT NOT NULL UNIQUE,
       password_hash TEXT NOT NULL,
       name TEXT,
       role TEXT NOT NULL DEFAULT 'admin',
       is_active INTEGER NOT NULL DEFAULT 1,
       last_login_at INTEGER,
       created_at INTEGER NOT NULL
     )`,
  ).run();
  const count = await env.DB.prepare(
    'SELECT COUNT(*) as n FROM admin_users',
  ).first();
  if (count && count.n > 0) return false;
  const id = genId('adm');
  const now = Date.now();
  const pwd = await hashPassword(secret);
  // Insertion conditionnelle en UNE requête : « table vide » est vérifié
  // au moment même de l'écriture. Avant le 06/10/2026, deux premières
  // connexions simultanées voyaient toutes deux 0 compte, la seconde
  // insertion heurtait UNIQUE(email) et la connexion finissait en 500
  // (prouvé : 10 connexions → 9 × 500). Le SELECT ci-dessus reste un
  // raccourci pour le cas courant (comptes déjà présents).
  const res = await env.DB
    .prepare(
      `INSERT INTO admin_users
        (id, email, password_hash, name, role, is_active, created_at)
       SELECT ?, ?, ?, ?, ?, 1, ?
       WHERE NOT EXISTS (SELECT 1 FROM admin_users)
       ON CONFLICT DO NOTHING`,
    )
    .bind(id, 'admin', pwd, 'Super Admin', 'super_admin', now)
    .run();
  return !!(res && res.meta && res.meta.changes === 1);
}

// ---------------------------------------------------------
//  Audit log helper
// ---------------------------------------------------------
// ---------------------------------------------------------
//  Idempotence des écritures critiques (activation)
// ---------------------------------------------------------
//  Le panel envoie `Idempotency-Key: <uuid>` (un par clic). La première
//  requête s'exécute et sa réponse est gardée 24 h ; toute requête qui
//  rejoue la même clé avec le même corps reçoit la MÊME réponse
//  (`Idempotent-Replayed: true`), sans réactiver ni redébiter. Même clé,
//  corps différent → 409. Clé en cours (deux onglets, double clic
//  simultané) → 409 `idempotency_in_progress`, à réessayer. Sans clé :
//  comportement d'avant (compatibilité des anciens panels).
const IDEMPOTENCY_TTL_MS = 24 * 3600 * 1000;
const _idempotencyReady = new WeakSet();
async function ensureIdempotencyTable(env) {
  if (_idempotencyReady.has(env.DB)) return;
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS idempotency_keys ('
    + 'k TEXT PRIMARY KEY, actor_id TEXT, request_hash TEXT NOT NULL, '
    + 'status INTEGER, body_json TEXT, created_at INTEGER NOT NULL, '
    + 'committed_at INTEGER, commit_ref TEXT)',
  ).run();
  // Table créée avant l'ajout du marqueur : colonnes additives.
  for (const col of ['committed_at INTEGER', 'commit_ref TEXT']) {
    try { await env.DB.prepare(`ALTER TABLE idempotency_keys ADD COLUMN ${col}`).run(); } catch (_) { /* déjà là */ }
  }
  _idempotencyReady.add(env.DB);
}

async function sha256Hex(text) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

/// Réservation sans réponse ni engagement plus vieille que ce délai : la
/// requête qui l'a prise est morte AVANT d'écrire quoi que ce soit (un Worker
/// ne vit pas 60 s sur cette route). Une nouvelle tentative peut la reprendre.
const IDEMPOTENCY_STALE_MS = 60 * 1000;

async function withIdempotency(request, env, actor, route, run, recover = null) {
  const key = (request.headers.get('Idempotency-Key') || '').trim();
  if (!key) return run(request, null);
  if (!/^[A-Za-z0-9_-]{8,128}$/.test(key)) {
    return errResp('bad_idempotency_key', 'Idempotency-Key : 8 à 128 caractères [A-Za-z0-9_-].', 400);
  }
  await ensureIdempotencyTable(env);
  const bodyText = await request.text();
  // La clé est propre à l'acteur : deux comptes ne partagent jamais une réponse.
  const k = `${actor.type}:${actor.id}:${key}`;
  const hash = await sha256Hex(`${route}\n${bodyText}`);
  const now = Date.now();
  const prev = await env.DB
    .prepare('SELECT request_hash, status, body_json, created_at, committed_at, commit_ref FROM idempotency_keys WHERE k = ?')
    .bind(k).first();
  if (prev) {
    if (prev.request_hash !== hash) {
      return errResp('idempotency_mismatch',
        'Cette clé a déjà servi pour une autre requête. Génère une nouvelle clé.', 409);
    }
    if (prev.status != null) {
      const res = jsonResp(JSON.parse(prev.body_json || 'null'), prev.status);
      return withResponseHeader(res, 'Idempotent-Replayed', 'true');
    }
    if (prev.committed_at != null && recover) {
      // La requête d'origine a ENGAGÉ son écriture puis est morte avant de
      // garder sa réponse : on la reconstruit depuis le marqueur écrit dans
      // la même transaction, puis on la garde (les rejeux suivants sont
      // identiques à celle-ci). Rien n'est réexécuté.
      let ref = null;
      try { ref = JSON.parse(prev.commit_ref || 'null'); } catch (_) { ref = null; }
      const rebuilt = await recover(ref);
      const text = await rebuilt.clone().text();
      await env.DB.prepare('UPDATE idempotency_keys SET status = ?, body_json = ? WHERE k = ? AND status IS NULL')
        .bind(rebuilt.status, text, k).run();
      return withResponseHeader(rebuilt, 'Idempotent-Replayed', 'recovered');
    }
    if (prev.committed_at == null && now - Number(prev.created_at || 0) > IDEMPOTENCY_STALE_MS) {
      // Réservation morte sans engagement : on la reprend (une seule
      // reprise gagne, grâce à la condition sur created_at).
      const took = await env.DB.prepare(
        'UPDATE idempotency_keys SET created_at = ? WHERE k = ? AND status IS NULL AND committed_at IS NULL AND created_at = ?',
      ).bind(now, k, prev.created_at).run();
      if (!(took && took.meta && took.meta.changes === 1)) {
        return errResp('idempotency_in_progress',
          'La même activation est déjà en cours. Réessaie dans quelques secondes.', 409);
      }
    } else {
      return errResp('idempotency_in_progress',
        'La même activation est déjà en cours. Réessaie dans quelques secondes.', 409);
    }
  } else {
    try {
      await env.DB.prepare(
        'INSERT INTO idempotency_keys (k, actor_id, request_hash, status, body_json, created_at) '
        + 'VALUES (?, ?, ?, NULL, NULL, ?)',
      ).bind(k, actor.id, hash, now).run();
    } catch (_) {
      // Clé primaire déjà prise : une requête jumelle vient de passer.
      return errResp('idempotency_in_progress',
        'La même activation est déjà en cours. Réessaie dans quelques secondes.', 409);
    }
  }
  let res;
  try {
    // `slot` : le gestionnaire écrit le marqueur d'engagement DANS sa
    // transaction métier (voir handleActivate).
    res = await run(new Request(request, { body: bodyText }), { key: k });
  } catch (e) {
    // Échec AVANT engagement : la clé est libérée pour une nouvelle tentative.
    // Échec APRÈS engagement : la clé est gardée, le rejeu reconstruira.
    try {
      await env.DB.prepare('DELETE FROM idempotency_keys WHERE k = ? AND committed_at IS NULL').bind(k).run();
    } catch (_) { /* la réservation deviendra reprenable après IDEMPOTENCY_STALE_MS */ }
    throw e;
  }
  const text = await res.clone().text();
  await env.DB.prepare('UPDATE idempotency_keys SET status = ?, body_json = ? WHERE k = ?')
    .bind(res.status, text, k).run();
  if (Math.random() < 0.05) {
    try {
      await env.DB.prepare('DELETE FROM idempotency_keys WHERE created_at < ?')
        .bind(now - IDEMPOTENCY_TTL_MS).run();
    } catch (_) { /* nettoyage best-effort */ }
  }
  return res;
}

/// Réponse d'activation reconstruite depuis le marqueur d'engagement.
function recoverActivationResponse(ref) {
  if (!ref || !ref.license_id) {
    return errResp('idempotency_unrecoverable', 'Activation engagée mais illisible. Relis la fiche.', 409);
  }
  return jsonResp({
    ok: true,
    license_id: ref.license_id,
    device_id: ref.device_id,
    customer_id: ref.customer_id,
    mac: ref.mac,
    plan: ref.plan,
    expires_at: ref.expires_at === undefined ? null : ref.expires_at,
    credits_charged: ref.credits_charged || 0,
    credit_balance: ref.credit_balance === undefined ? null : ref.credit_balance,
    renewed: !!ref.renewed,
    order_id: null,
    trace_id: ref.trace_id || null,
    recovered: true,
  }, 201);
}

// Colonne de corrélation du journal d'audit (ajout additif, une fois par
// isolate) : `X-Request-Id` de la requête → l'action du panel, l'écriture
// en base et la réponse portent le même identifiant.
const _auditCorrelationReady = new WeakSet();
async function ensureAuditCorrelationColumn(env) {
  if (!env.DB || _auditCorrelationReady.has(env.DB)) return;
  try { await env.DB.prepare('ALTER TABLE audit_logs ADD COLUMN correlation_id TEXT').run(); } catch (_) { /* déjà là */ }
  _auditCorrelationReady.add(env.DB);
}

// Ne conserver dans les détails qu'un ensemble fermé de faits utiles.
// Les champs libres, paramètres de configuration et objets imbriqués ne
// sont pas des preuves d'état. Les références restent dans leurs colonnes.
function auditFacts(value) {
  if (!value || typeof value !== 'object') return null;
  const facts = {};
  for (const [k,v] of Object.entries(value)) {
    if (/^(?:status|count|amount|amount_cents|balance|cost|credits_charged|credit_balance|devices|events|expires_at|started_at|took_ms|rev|rollback_of|days|trialDays|min_build_ts|enabled|is_active|max_activations|max_sub_resellers)$/.test(k)
        && (v == null || typeof v === 'boolean' || Number.isFinite(v))) facts[k] = v;
    if (/^(?:method|status|plan|kind|platform|role|type|block_status)$/.test(k)
        && typeof v === 'string' && /^(?:GET|POST|DELETE|PUT|PATCH|active|inactive|pending|banned|frozen|suspended|expired|monthly|quarterly|biannual|yearly|lifetime|custom|trial(?:_?\d+[hd]?)?|mac|device|customer|email|trace|tv|mobile|admin|super_admin|reseller|support|m3u|xtream)$/.test(v)) facts[k] = v;
    if (k === 'currency' && typeof v === 'string' && /^[A-Z]{3}$/.test(v)) facts[k] = v;
    if (k === 'types' && Array.isArray(v)) facts.types = v.filter(t => t === 'm3u' || t === 'xtream');
  }
  return facts;
}

function readAuditFacts(text) {
  try { return text ? JSON.stringify(auditFacts(JSON.parse(text))) : null; }
  catch { return null; }
}

function auditReference(type, id) {
  if (!id || type === 'session') return null;
  if (type === 'route') return safeRoute({url:'https://audit.invalid' + id});
  return /^[a-z0-9_-]{1,100}$/i.test(id) ? id : null;
}

function auditCorrelation(value) {
  if (!value || value.length > 64) return null;
  // UUID du panel, repli historique et anciennes références de trace.
  return /^(?:[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}|(?:trace|req|k|nova|novatube)-[a-z\d_-]{5,})$/i.test(value)
    ? value : null;
}

export async function logAudit(env, request, actor, action, target, before, after) {
  try {
    await ensureAuditCorrelationColumn(env);
    // Conserver le lien avec la fiche via l'identifiant interne sans recopier
    // l'adresse MAC dans le journal.
    const reference = /^MK(?::[A-F0-9]{2}){5}$/i.test(target.id || '')
      ? (await env.DB.prepare('SELECT id FROM devices WHERE mac=?').bind(target.id).first())?.id ?? null
      : auditReference(target.type, target.id);
    await env.DB
      .prepare(
        `INSERT INTO audit_logs
          (id, actor_type, actor_id, action, target_type, target_id,
           before_json, after_json, ip, user_agent, created_at, correlation_id)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        genId('aud'),
        actor.type,
        actor.id,
        action,
        target.type || null,
        reference,
        before ? JSON.stringify(auditFacts(before)) : null,
        after ? JSON.stringify(auditFacts(after)) : null,
        null,
        null,
        Date.now(),
        auditCorrelation(request?.headers?.get('X-Request-Id')),
      )
      .run();
  } catch (e) {
    // L'audit ne doit JAMAIS faire planter une écriture métier.
    // On journalise la cause, pas le contenu (il peut contenir un mot de passe).
    console.error(JSON.stringify({
      level: 'error',
      source: 'api_v1',
      route: 'audit_log',
      message: redact(e && e.message ? e.message : e),
    }));
  }
}

// =========================================================
//  ROUTER PRINCIPAL — point d'entree depuis worker.js
// =========================================================
//  worker.js fait : `if (path.startsWith('/api/v1/')) return apiV1(request, env)`
//  On parse ici la suite du path et on dispatch.
// =========================================================

// Point d'entrée /api/v1/* — enveloppe TOUT dans un try/catch afin que
// la moindre exception renvoie une réponse JSON AVEC les en-têtes CORS.
// Sinon, un crash (ex. table D1 absente) renvoie un 500 BRUT sans CORS →
// le navigateur le voit comme une panne réseau et le panel affiche
// "Connexion impossible". Le journal conserve une catégorie d'erreur.
/// Identifiant de corrélation accepté du client (panel) : court, sans
/// caractère de contrôle. Sinon on en fabrique un.
function requestIdFrom(request) {
  const given = (request.headers.get('X-Request-Id') || '').trim();
  return /^[A-Za-z0-9_.:-]{8,64}$/.test(given) ? given : crypto.randomUUID();
}

/// Même requête, avec l'identifiant de corrélation posé en en-tête : les
/// gestionnaires (audit, événement d'activation) le lisent là.
function withRequestId(request, requestId, receivedAt = Date.now()) {
  const headers = new Headers(request.headers);
  headers.set('X-Request-Id', requestId);
  // T1 (réception API, horloge serveur) : posé ici, lu par orderOpts().
  headers.set('X-Api-Received-At', String(receivedAt));
  return new Request(request, { headers });
}

/// Mesures et corrélation d'un ordre box (06/10/2026) :
///   T0 = X-Client-Sent-At (horloge du navigateur, gardée si < 24 h d'écart),
///   T1 = réception API, T2 = maintenant (appelé juste après la transaction).
function orderOpts(request, extra = {}) {
  const t1 = Number(request.headers.get('X-Api-Received-At')) || null;
  const t0raw = Number(request.headers.get('X-Client-Sent-At'));
  const t0 = Number.isFinite(t0raw) && t0raw > 0 && t1 && Math.abs(t1 - t0raw) < 24 * 3600 * 1000
    ? t0raw : null;
  return { traceId: request.headers.get('X-Request-Id') || null, t0, t1, t2: Date.now(), ...extra };
}

function withResponseHeader(res, name, value) {
  const headers = new Headers(res.headers);
  headers.set(name, value);
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}

export async function apiV1(request, env) {
  let res;
  const origin = request.headers.get('Origin');
  if (origin && !originAllowed(origin, env)) return applyCors(request, env, errResp('origin_denied', 'Origine non autorisée.', 403));
  const mutating = ['POST','PUT','PATCH','DELETE'].includes(request.method);
  if (mutating) {
    try {
      const text = await request.clone().text();
      if (text.length > 262144 || !validateWriteBody(text.trim() ? JSON.parse(text) : {})) return applyCors(request, env, errResp('bad_json', 'Corps JSON invalide ou trop volumineux.', 400));
    } catch { return applyCors(request, env, errResp('bad_json', 'Corps JSON invalide.', 400)); }
  }
  // Identifiant de corrélation : le panel l'envoie (ou on le fabrique), il
  // suit la requête jusqu'au journal d'audit et revient dans la réponse
  // (`X-Request-Id`). Le journal Worker porte la cause réelle, redactée.
  const requestId = requestIdFrom(request);
  const receivedAt = Date.now();
  try {
    if (request.method === 'OPTIONS') {
      res = new Response(null, { status: 204, headers: JSON_HEADERS });
    } else {
      res = await apiV1Inner(withRequestId(request, requestId, receivedAt), env);
    }
    if (mutating && !res.ok && new URL(request.url).pathname.includes('/auth/')) {
      await logAudit(env, request, {type:'anonymous',id:'auth'}, 'auth.failure', {type:'route',id:new URL(request.url).pathname}, null, {status:res.status});
    }
    if (mutating && res.ok && !new URL(request.url).pathname.includes('/auth/')) {
      const a = await requireAuth(request, env);
      if (a.user) await logAudit(env, request, { type: a.user.role === 'reseller' ? 'reseller' : 'admin', id: a.user.sub }, 'http.write', { type: 'route', id: new URL(request.url).pathname }, null, { method: request.method, status: res.status });
    }
    res = withResponseHeader(res, 'X-Request-Id', requestId);
  } catch (e) {
    const raw = (e && e.message) ? String(e.message) : String(e);
    // La requête peut proposer un identifiant libre. Un identifiant généré
    // par le serveur relie la réponse d'erreur à la trace publique.
    const errorId = crypto.randomUUID();
    console.error(JSON.stringify({
      level: 'error',
      source: 'api_v1',
      request_id: errorId,
      route: safeRoute(request),
      message: redact(raw),
    }));
    if (/reseller_(expired|plan_limit|activation_limit|child_limit)/.test(raw)) return applyCors(request, env, errResp('reseller_limit', 'Limite du revendeur atteinte, plan interdit ou compte expiré.', 403));
    res = jsonResp({
      error: 'internal_error',
      message: 'Erreur interne.',
      request_id: errorId,
    }, 500);
  }
  return applyCors(request, env, res);
}

/// COUNT + page. Le SQL de liste DOIT se terminer par « LIMIT ? OFFSET ? ».
async function pagedQuery(env, countSql, countBinds, listSql, listBinds, limit, offset) {
  const countRow = await env.DB.prepare(countSql).bind(...countBinds).first();
  const total = num(countRow, 'n');
  const rs = await env.DB.prepare(listSql).bind(...listBinds, limit, offset).all();
  return pageEnvelope(rs.results || [], total, limit, offset);
}

async function apiV1Inner(request, env) {
  if (!env.DB) {
    return errResp(
      'db_unbound',
      'D1 database binding "DB" is missing. Did you run `wrangler d1 create`?',
      500,
    );
  }

  if (['POST','PUT','PATCH','DELETE'].includes(request.method)) await policySchema(env);
  const url = new URL(request.url);
  // Strip "/api/v1/" prefix → on garde ex. "auth/login"
  const sub = url.pathname.replace(/^\/api\/v1\/?/, '');
  const parts = sub.split('/').filter(Boolean);

  if (sub === 'auth/refresh' && request.method === 'POST') {
    const refreshed = await refreshSession(env, request);
    if (!refreshed) return errResp('bad_refresh', 'Session expirée.', 401);
    const user = await hydrateActor(env, { ...refreshed, iat: Math.floor(Date.now()/1000), iat_ms: Date.now() });
    if (!user) return errResp('bad_refresh', 'Session révoquée.', 401);
    await logAudit(env, request, {type:user.role === 'reseller' ? 'reseller' : 'admin',id:user.sub}, 'session.refresh', {type:'session',id:refreshed.sid}, null, null);
    const res = jsonResp({ token: await signJwt({ ...user, sid: refreshed.sid }, authSecret(env)) });
    return withResponseHeader(res, 'Set-Cookie', sessionCookie(refreshed.refresh));
  }
  // --- /auth/* (pas d'auth requise pour login) ---
  if (parts[0] === 'auth') {
    if (parts[1] === 'login' && request.method === 'POST') {
      return handleLogin(request, env);
    }
    // Login revendeur (compte de la table `resellers`, role 'reseller').
    if (parts[1] === 'reseller' && parts[2] === 'login' && request.method === 'POST') {
      return handleResellerLogin(request, env);
    }
    // Auto-inscription revendeur (PUBLIC) — le lien unique à partager.
    if (parts[1] === 'reseller' && parts[2] === 'signup' && request.method === 'POST') {
      return handleResellerSignup(request, env);
    }
    if (parts[1] === 'me' && request.method === 'GET') {
      const a = await requireAuth(request, env);
      if (a.error) return a.error;
      return jsonResp({ user: a.user });
    }
  }

  // Ajout de jours d'essai. Le secret admin (en-tête) suffit, comme
  // les routes /admin/*. Sinon on tombe sur le JWT plus bas.
  if (parts[0] === 'trial-extend' && parts.length === 1 && request.method === 'POST') {
    if (adminSecretMatches(request, env)) {
      return handleTrialExtend(request, env, { type: 'admin', id: 'admin_secret' });
    }
  }

  // --- Tout le reste requiert un JWT ---
  const a = await requireAuth(request, env);
  if (a.error) return a.error;
  // Le type d'acteur depend du role porte par le JWT. Un revendeur
  // (role 'reseller') est cloisonne a ses propres donnees.
  const isReseller = a.user.role === 'reseller';
  const actor = { type: isReseller ? 'reseller' : 'admin', id: a.user.sub };
  if (['POST','PUT','PATCH','DELETE'].includes(request.method) && !['me','auth'].includes(parts[0]) && !['super_admin','reseller'].includes(a.user.role)) return errResp('forbidden', 'Rôle en lecture seule.', 403);
  if (parts[0] === 'auth' && parts[1] === 'logout' && request.method === 'POST') {
    await logAudit(env, request, actor, 'session.logout', { type: 'session', id: a.user.sid || 'legacy' }, null, null);
    await revokeSession(env, a.user.sid);
    return withResponseHeader(jsonResp({ ok: true }), 'Set-Cookie', sessionCookie('', 0));
  }
  if (parts[0] === 'me' && parts[1] === 'logout-all' && request.method === 'POST') {
    await logAudit(env, request, actor, 'session.logout_all', { type: 'account', id: a.user.sub }, null, null);
    await revokeSessions(env, a.user);
    const table = isReseller ? 'resellers' : 'admin_users';
    await ensurePasswordChangedColumn(env, table);
    await env.DB.prepare(`UPDATE ${table} SET password_changed_at=? WHERE id=?`).bind(Date.now(), a.user.sub).run();
    return withResponseHeader(jsonResp({ ok: true }), 'Set-Cookie', sessionCookie('', 0));
  }
  if (parts[0] === 'me' && parts[1] === 'sessions' && request.method === 'GET') {
    await securitySchema(env);
    const rows = await env.DB.prepare('SELECT id, created_at, expires_at FROM auth_sessions WHERE actor=? AND expires_at>? ORDER BY created_at DESC').bind((isReseller ? 'reseller:' : 'admin:') + a.user.sub, Date.now()).all();
    return jsonResp({ items: rows.results });
  }
  if (parts[0] === 'me' && parts[1] === '2fa') {
    if (request.method === 'GET') return jsonResp(await factorStatus(env, a.user));
    if (request.method !== 'POST') return errResp('method', 'POST requis.', 405);
    if (!await rateLimitHit(env, request, 'factor:' + a.user.sub, 10, 600000)) return errResp('rate_limited', 'Trop de tentatives.', 429);
    const body = await request.json();
    const table = isReseller ? 'resellers' : 'admin_users';
    const row = await env.DB.prepare(`SELECT password_hash FROM ${table} WHERE id=?`).bind(a.user.sub).first();
    if (!row || !await verifyPassword(String(body.password || ''), row.password_hash)) return errResp('bad_current', 'Mot de passe actuel incorrect.', 401);
    if (parts[2] === 'setup') {
      if (String(env.ACCOUNT_ENCRYPTION_KEY || env.ADMIN_SECRET || '').length < 32) return errResp('security_unconfigured', 'Clé de chiffrement dédiée à configurer.', 503);
      const setup = await startFactor(env, a.user);
      return setup ? jsonResp(setup) : errResp('already_enabled', '2FA déjà active.', 409);
    }
    if (parts[2] === 'confirm') {
      const recovery = await confirmFactor(env, a.user, body.code);
      if (!recovery) return errResp('bad_code', 'Code invalide ou expiré.', 400);
      await revokeSessions(env, a.user, a.user.sid);
      return jsonResp({ enabled: true, recovery_codes: recovery });
    }
    if (parts[2] === 'disable') {
      if (!await verifyFactor(env, a.user, body.code, body.recovery === true)) return errResp('bad_code', 'Code invalide ou déjà utilisé.', 400);
      await disableFactor(env, a.user); await revokeSessions(env, a.user, a.user.sid);
      return jsonResp({ enabled: false });
    }
  }

  if (parts[0] === 'resellers' && parts[1] && parts[2] === 'limits') {
    if (a.user.role !== 'super_admin' && !(a.user.role === 'reseller' && a.user.sub === parts[1] && request.method === 'GET')) return errResp('forbidden', 'Propriétaire uniquement.', 403);
    const exists = await env.DB.prepare('SELECT id FROM resellers WHERE id=?').bind(parts[1]).first();
    if (!exists) return errResp('not_found', 'Revendeur introuvable.', 404);
    if (request.method === 'GET') return jsonResp(await getPolicy(env, parts[1]));
    if (request.method === 'PUT') {
      const policy = parsePolicy(await request.json());
      if (!policy) return errResp('bad_limits', 'Limites invalides.', 400);
      const before = await getPolicy(env, parts[1]);
      await savePolicy(env, parts[1], policy);
      await logAudit(env, request, actor, 'reseller.limits', {type:'reseller',id:parts[1]}, before, policy);
      return jsonResp(policy);
    }
  }
  if (parts[0] === 'resellers' && parts.length === 2 && request.method === 'DELETE') {
    if (a.user.role !== 'super_admin') return errResp('forbidden', 'Propriétaire uniquement.', 403);
    const body = await request.json();
    if (body.confirm !== parts[1]) return errResp('confirmation_required', 'Confirmation explicite requise.', 400);
    const row = await env.DB.prepare('SELECT id, email, credit_balance FROM resellers WHERE id=?').bind(parts[1]).first();
    if (!row) return errResp('not_found', 'Revendeur introuvable.', 404);
    const refs = await env.DB.prepare('SELECT (SELECT COUNT(*) FROM devices WHERE reseller_id=?) + (SELECT COUNT(*) FROM customers WHERE reseller_id=?) + (SELECT COUNT(*) FROM licenses WHERE reseller_id=?) + (SELECT COUNT(*) FROM resellers WHERE parent_reseller_id=?) + (SELECT COUNT(*) FROM credit_ledger WHERE reseller_id=?) AS n').bind(parts[1],parts[1],parts[1],parts[1],parts[1]).first();
    if (refs.n || row.credit_balance) return errResp('reseller_in_use', 'Historique ou clients liés : suspends ce compte pour préserver leurs droits.', 409);
    await securitySchema(env);
    const account = 'reseller:' + parts[1];
    const removed = await env.DB.batch([
      env.DB.prepare(`DELETE FROM resellers WHERE id=? AND credit_balance=0
        AND NOT EXISTS(SELECT 1 FROM customers WHERE reseller_id=resellers.id)
        AND NOT EXISTS(SELECT 1 FROM devices WHERE reseller_id=resellers.id)
        AND NOT EXISTS(SELECT 1 FROM licenses WHERE reseller_id=resellers.id)
        AND NOT EXISTS(SELECT 1 FROM credit_ledger WHERE reseller_id=resellers.id)
        AND NOT EXISTS(SELECT 1 FROM resellers child WHERE child.parent_reseller_id=resellers.id)`).bind(parts[1]),
      env.DB.prepare('DELETE FROM reseller_limits WHERE reseller_id=? AND NOT EXISTS(SELECT 1 FROM resellers WHERE id=?)').bind(parts[1],parts[1]),
      ...['auth_sessions','auth_factors','auth_recovery'].map(table => env.DB.prepare(`DELETE FROM ${table} WHERE actor=? AND NOT EXISTS(SELECT 1 FROM resellers WHERE id=?)`).bind(account,parts[1])),
    ]);
    if (!removed[0].meta?.changes) return errResp('reseller_in_use', 'Ce compte a changé : suspends-le pour préserver son historique.', 409);
    await logAudit(env, request, actor, 'reseller.delete', {type:'reseller',id:parts[1]}, row, null);
    return jsonResp({ok:true});
  }

  // /stats/overview
  if (parts[0] === 'stats' && parts[1] === 'overview') {
    return handleStatsOverview(env, a.user);
  }

  // /backup — export métier expurgé du propriétaire.
  if (parts[0] === 'backup' && parts.length === 1) {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (request.method === 'GET') return handleBackup(env);
  }

  // /audit-logs — historique des modifications (qui/quoi/quand). Owner.
  if (parts[0] === 'audit-logs' && parts.length === 1 && request.method === 'GET') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    return handleAuditLogsList(request, env);
  }

  // /references — carnet : MAC activées + username(s) Xtream (SANS mot de
  // passe), pour le support. Owner = tout ; revendeur = ses appareils.
  if (parts[0] === 'references' && parts.length === 1 && request.method === 'GET') {
    return handleReferencesList(request, env, a.user);
  }

  // /me — profil de l'acteur courant (+ solde de credits si revendeur)
  if (parts[0] === 'me' && parts.length === 1 && request.method === 'GET') {
    return handleMe(env, a.user);
  }

  // /me/password — changer SON PROPRE mot de passe (admin ou revendeur).
  if (parts[0] === 'me' && parts[1] === 'password' && request.method === 'POST') {
    return handleChangeOwnPassword(request, env, a.user, actor);
  }

  // /plan-costs — cout en credits de chaque plan
  if (parts[0] === 'plan-costs' && parts.length === 1) {
    if (request.method === 'GET') return handlePlanCostsList(env);
    if (request.method === 'PUT') {
      if (!isOwner(a.user)) return errResp('forbidden', 'Owner only', 403);
      return handlePlanCostsUpdate(request, env, actor);
    }
  }

  // /resellers — gestion des revendeurs + credits (owner)
  // /resellers — owner ET revendeurs (un revendeur gere ses sous-revendeurs).
  // Les permissions fines (parent-enfant) sont verifiees dans les handlers.
  if (parts[0] === 'resellers') {
    // Gérer des sous-revendeurs = capacité 'resellers' (niveau confiance).
    // L'admin a toujours accès ; un revendeur basique/standard non.
    if (isReseller && !resellerCan(a.user, 'resellers')) {
      return errResp('forbidden', 'Ton niveau ne permet pas de gérer des revendeurs.', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleResellersList(env, a.user);
      if (request.method === 'POST') return handleResellersCreate(request, env, actor, a.user);
    }
    if (parts.length === 2) {
      const rid = parts[1];
      if (request.method === 'GET') return handleResellersGet(env, rid, a.user);
      if (request.method === 'PATCH') return handleResellersUpdate(request, env, rid, actor, a.user);
    }
    if (parts.length === 3 && parts[2] === 'credits') {
      const rid = parts[1];
      if (request.method === 'POST') return handleResellerCreditsIssue(request, env, rid, actor, a.user);
      if (request.method === 'GET') return handleResellerCreditsList(env, rid, a.user);
    }
  }

  // /activate — activer un appareil par sa MAC (owner OU revendeur).
  // Cree client+device+licence et debite les credits du revendeur.
  if (parts[0] === 'activate' && parts.length === 1 && request.method === 'POST') {
    if (!resellerCan(a.user, 'activate')) {
      return errResp('forbidden', 'Ton compte n\'a pas le droit d\'activer des appareils.', 403);
    }
    // Double clic, nouvelle tentative après un délai dépassé, deux onglets :
    // la même `Idempotency-Key` rejoue la réponse déjà engagée au lieu de
    // réactiver (et redébiter). Sans clé : comportement d'avant.
    return withIdempotency(request, env, actor, 'activate',
      (req, slot) => handleActivate(req, env, a.user, actor, slot),
      async (ref) => recoverActivationResponse(ref));
  }

  // /transfer — déplacer un abonnement d'une ancienne MAC vers une
  // nouvelle (changement d'appareil) SANS perdre le temps payé. Requiert
  // le droit 'activate' (revendeur) ; l'admin a toujours accès.
  if (parts[0] === 'transfer' && parts.length === 1 && request.method === 'POST') {
    if (!resellerCan(a.user, 'activate')) {
      return errResp('forbidden', 'Ton compte n\'a pas le droit de transférer.', 403);
    }
    return handleDeviceTransfer(request, env, a.user, actor);
  }

  // Ajouter des jours d'essai à UNE MAC déjà connue. Réservé à
  // l'administrateur (JWT super_admin, signé avec ADMIN_SECRET).
  if (parts[0] === 'trial-extend' && parts.length === 1 && request.method === 'POST') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Seul l’administrateur peut ajouter des jours d’essai.', 403);
    }
    return handleTrialExtend(request, env, actor);
  }

  // /families — lecture des familles DÉJÀ créées. On ne crée plus de
  // clone : POST (nouvelle famille, nouveau membre, nouveau lien) est
  // refusé. Les lignes, colonnes et licences existantes restent.
  // GET et DELETE continuent de fonctionner.
  if (parts[0] === 'families') {
    if (!resellerCan(a.user, 'activate')) {
      return errResp('forbidden', 'Ton compte n\'a pas le droit de gérer des familles.', 403);
    }
    await ensureFamiliesTables(env);
    if (request.method === 'POST') {
      return errResp(
        'family_clone_disabled',
        'Le clonage familial n’est plus proposé. Les appareils déjà activés en famille continuent de fonctionner.',
        403,
      );
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleFamiliesList(env, a.user);
      if (request.method === 'POST') return handleFamiliesCreate(request, env, actor, a.user);
    }
    if (parts.length === 2) {
      const fid = parts[1];
      if (request.method === 'GET') return handleFamiliesGet(env, fid, a.user);
      if (request.method === 'DELETE') return handleFamiliesDelete(env, fid, actor, a.user);
    }
    if (parts.length === 3 && parts[2] === 'members' && request.method === 'POST') {
      return handleFamilyAddMember(request, env, a.user, actor, parts[1]);
    }
    if (parts.length === 4 && parts[2] === 'members' && request.method === 'DELETE') {
      return handleFamilyRemoveMember(env, parts[1], decodeMac(parts[3]), actor, a.user);
    }
    // Liens M3U distribuables (une source → plusieurs liens séparés).
    if (parts.length === 3 && parts[2] === 'links' && request.method === 'POST') {
      return handleFamilyCreateLink(request, env, a.user, actor, parts[1]);
    }
    if (parts.length === 4 && parts[2] === 'links' && request.method === 'DELETE') {
      return handleFamilyDeleteLink(env, parts[1], parts[3], actor, a.user);
    }
  }

  // /apps
  if (parts[0] === 'apps') {
    if (parts.length === 1) {
      if (request.method === 'GET') return handleAppsList(env, a.user);
      if (request.method === 'POST') {
        if (a.user.role !== 'super_admin') {
          return errResp('forbidden', 'Only super_admin can create apps', 403);
        }
        return handleAppsCreate(request, env, actor);
      }
    }
    if (parts.length === 2) {
      const id = parts[1];
      if (request.method === 'GET') return handleAppsGet(env, id);
      if (request.method === 'PATCH') {
        if (a.user.role !== 'super_admin') {
          return errResp('forbidden', 'Only super_admin can edit apps', 403);
        }
        return handleAppsUpdate(request, env, id, actor);
      }
    }
  }

  // /servers — serveurs IPTV par défaut proposés dans l'app cliente.
  // Le client ne saisit jamais d'URL : il choisit « Serveur 1/2/3… »
  // et tape son code Xtream. Gestion réservée à l'admin (les
  // revendeurs n'y touchent pas).
  if (parts[0] === 'servers') {
    if (isReseller) return errResp('forbidden', 'Admin only', 403);
    if (parts.length === 1) {
      if (request.method === 'GET') return handleServersList(env);
      if (request.method === 'POST') return handleServersCreate(request, env, actor);
    }
    if (parts.length === 2) {
      const sid = parts[1];
      if (request.method === 'PATCH') return handleServersUpdate(request, env, sid, actor);
      if (request.method === 'DELETE') return handleServersDelete(request, env, sid, actor);
    }
  }

  // /announcements — notifications broadcast envoyées à TOUTES les apps.
  // RÉSERVÉ à l'owner (super_admin) : un revendeur ne peut PAS notifier
  // tout le parc. L'app lit la dernière annonce via GET /api/announcement
  // (public) au démarrage et l'affiche comme une notif douce.
  if (parts[0] === 'announcements') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleAnnouncementsList(env);
      if (request.method === 'POST') {
        return handleAnnouncementsCreate(request, env, actor);
      }
      if (request.method === 'DELETE') {
        return handleAnnouncementsClear(env, actor, request);
      }
    }
    if (parts.length === 2) {
      // /announcements/settings → interrupteur global ON/OFF.
      if (parts[1] === 'settings') {
        if (request.method === 'GET') return handleAnnouncementsSettingsGet(env);
        if (request.method === 'PUT') {
          return handleAnnouncementsSettingsPut(request, env, actor);
        }
      } else {
        // /announcements/:id → supprimer ou activer/désactiver.
        if (request.method === 'DELETE') {
          return handleAnnouncementsDelete(env, parts[1], actor, request);
        }
        if (request.method === 'PATCH') {
          return handleAnnouncementsUpdate(request, env, parts[1], actor);
        }
      }
    }
  }

  // /home-layout — accueil dynamique (Module 1/8). Owner uniquement.
  if (parts[0] === 'home-layout') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleHomeLayoutGet(env);
      if (request.method === 'PUT') return handleHomeLayoutSave(request, env, actor);
    }
    if (parts.length === 2 && parts[1] === 'history' && request.method === 'GET') {
      return handleHomeLayoutHistory(env);
    }
    if (parts.length === 2 && parts[1] === 'restore' && request.method === 'POST') {
      return handleHomeLayoutRestore(request, env, actor);
    }
  }

  // /online — apps actuellement en ligne (présence). Owner uniquement.
  if (parts[0] === 'online' && parts.length === 1 && request.method === 'GET') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    return handleOnlineGet(request, env);
  }

  // /insights — pilotage (santé, argent, fraude). Lecture seule, owner uniquement.
  if (parts[0] === 'insights' && parts.length === 1 && request.method === 'GET') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    return jsonResp(await readInsights(env));
  }

  // /force-update — mise à jour forcée (bouton du panel). Owner uniquement.
  if (parts[0] === 'force-update') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    const fuPlatform = url.searchParams.get('platform');
    if (parts.length === 1) {
      if (request.method === 'GET') return handleForceUpdateGet(env, fuPlatform);
      if (request.method === 'POST') return handleForceUpdatePost(request, env, actor, fuPlatform);
    }
  }

  // /featured — "Favori du jour" (chaîne mise en avant). Owner uniquement.
  if (parts[0] === 'featured') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleFeaturedGet(env);
      if (request.method === 'POST') return handleFeaturedPost(request, env, actor);
    }
  }

  // /theme — thème de l'app (nom affiché + couleur d'accent + fond).
  // Owner uniquement. GET pour relire, PUT pour enregistrer.
  if (parts[0] === 'theme') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    // Thème PAR PLATEFORME : ?platform=tv (DeFew TV) ou rien (mobile).
    const themePlatform = url.searchParams.get('platform');
    if (parts.length === 1) {
      if (request.method === 'GET') return handleThemeGet(env, themePlatform);
      if (request.method === 'PUT') return handleThemePut(request, env, actor, themePlatform);
    }
    // /theme/automations — règles date → thème (ex. décembre → Noël).
    if (parts.length === 2 && parts[1] === 'automations') {
      if (request.method === 'GET') return handleThemeAutomationsGet(env, themePlatform);
      if (request.method === 'PUT') return handleThemeAutomationsPut(request, env, actor, themePlatform);
    }
  }

  // /ad — vidéo publicitaire jouée au démarrage de l'app. Owner.
  if (parts[0] === 'ad') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleAdGet(env);
      if (request.method === 'PUT') return handleAdPut(request, env, actor);
    }
  }

  // /pricing — tarifs affichés dans l'app (à vie / 1 an / essai + promo).
  // Owner uniquement. GET pour relire, PUT pour enregistrer.
  if (parts[0] === 'pricing') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handlePricingGet(env);
      if (request.method === 'PUT') return handlePricingPut(request, env, actor);
    }
  }

  // /feedback-prompt — invitation à laisser un avis (message + on/off). Owner.
  if (parts[0] === 'feedback-prompt') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1) {
      if (request.method === 'GET') return handleFeedbackPromptGet(env);
      if (request.method === 'PUT') return handleFeedbackPromptPut(request, env, actor);
    }
  }

  // /grant-trial-all — donne X jours (7 par défaut) à TOUS les appareils
  // actifs, puis le paywall revient tout seul. Owner. Action de lancement
  // du modèle payant (demande client : « +7 j à tous les actifs »).
  if (parts[0] === 'grant-trial-all') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1 && request.method === 'POST') {
      return handleGrantTrialAll(request, env, actor);
    }
  }

  // /feedback — liste des avis reçus des clients (lecture). Owner.
  if (parts[0] === 'feedback') {
    if (a.user.role !== 'super_admin') {
      return errResp('forbidden', 'Owner only', 403);
    }
    if (parts.length === 1 && request.method === 'GET') {
      return handleFeedbackList(env);
    }
  }

  // /blackbox/:mac — journal technique de la box (boîte noire).
  // Même MAC que l'activation. Lecture seule + « demander un envoi ».
  // Le texte stocké est déjà filtré (pas de lien, pas de mot de passe).
  // Un revendeur ne lit que ses propres appareils (sourceMacForActor).
  if (parts[0] === 'blackbox' && parts.length >= 2 && parts.length <= 3) {
    const gate = await sourceMacForActor(env, parts[1], a.user);
    if (gate.error) return gate.error;
    const mac = gate.mac;
    if (!isBlackboxMac(mac)) {
      return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
    }
    if (parts.length === 2 && request.method === 'GET') {
      const row = await readBlackBox(env, mac);
      return jsonResp({ mac, text: row.body, updated_at: row.updated_at });
    }
    if (parts.length === 3 && parts[2] === 'ask' && request.method === 'POST') {
      const requestedAt = await markBlackBoxAsked(env, mac, Date.now());
      return jsonResp({ ok: true, requested_at: requestedAt });
    }
  }

  // /sources/:mac — source IPTV (Xtream/M3U) assignée à un appareil
  // par sa MAC, poussée à l'app. Admin ET revendeurs (chacun provisionne
  // ses clients). GET pour relire, PUT pour (ré)assigner, DELETE pour
  // retirer.
  // /sources/:mac/revisions (GET) et /sources/:mac/rollback (POST).
  if (parts[0] === 'sources' && parts.length === 3 && parts[2] === 'revisions' && request.method === 'GET') {
    return handleSourceRevisions(env, parts[1], a.user);
  }
  if (parts[0] === 'sources' && parts.length === 3 && parts[2] === 'rollback' && request.method === 'POST') {
    if (!resellerCan(a.user, 'sources')) {
      return errResp('forbidden', 'Ton niveau ne permet pas de pousser une source.', 403);
    }
    return handleSourceRollback(request, env, parts[1], actor, a.user);
  }
  // /orders?mac=…|trace=… — ordres box suivis (états réels + accusés).
  if (parts[0] === 'orders' && parts.length === 1 && request.method === 'GET') {
    return handleOrdersList(request, env, a.user);
  }
  // /metrics/latency?hours=24 — p50/p95/p99 mesurés (admin).
  if (parts[0] === 'metrics' && parts[1] === 'latency' && request.method === 'GET') {
    if (!isOwner(a.user)) return errResp('forbidden', 'Réservé à l’administrateur.', 403);
    return handleLatencyMetrics(request, env);
  }
  // /timeline?q=… — chronologie client (boîte noire).
  if (parts[0] === 'timeline' && parts.length === 1 && request.method === 'GET') {
    return handleTimeline(request, env, actor, a.user);
  }

  if (parts[0] === 'sources' && parts.length === 2) {
    const mac = parts[1];
    if (request.method === 'GET') return handleSourceGet(env, mac, a.user);
    // Pousser/retirer une source = capacité 'sources' (niveau standard+).
    // Un revendeur 'basique' ne peut PAS configurer les sources clients.
    if ((request.method === 'PUT' || request.method === 'DELETE')
        && !resellerCan(a.user, 'sources')) {
      return errResp('forbidden', 'Ton niveau ne permet pas de pousser une source.', 403);
    }
    if (request.method === 'PUT') return handleSourcePut(request, env, mac, actor, a.user);
    if (request.method === 'DELETE') return handleSourceDelete(request, env, mac, actor, a.user);
  }

  // /customers
  if (parts[0] === 'customers') {
    if (parts.length === 1) {
      if (request.method === 'GET') return handleCustomersList(request, env, a.user);
      if (request.method === 'POST') return handleCustomersCreate(request, env, actor, a.user);
    }
    if (parts.length === 2) {
      const id = parts[1];
      if (request.method === 'GET') return handleCustomersGet(env, id, a.user);
      if (request.method === 'PATCH') return handleCustomersUpdate(request, env, id, actor, a.user);
    }
    if (parts.length === 3 && parts[2] === 'devices') {
      return handleCustomerDevices(env, parts[1], a.user);
    }
  }

  // /devices
  if (parts[0] === 'devices') {
    if (parts.length === 1) {
      if (request.method === 'GET') return handleDevicesList(request, env, a.user);
      if (request.method === 'POST') {
        if (isReseller) return errResp('forbidden', 'Passe par l\'activation.', 403);
        return handleDevicesCreate(request, env, actor);
      }
    }
    if (parts.length === 2) {
      const did = parts[1];
      // Geler / bannir / reactiver (block_status).
      if (request.method === 'PATCH') return handleDeviceUpdate(request, env, did, actor, a.user);
      // Supprimer la MAC.
      if (request.method === 'DELETE') return handleDeviceDelete(env, did, actor, a.user);
    }
    // /devices/:id/overview — fiche 360° (abonnement + présence + M-Trio).
    if (parts.length === 3 && parts[2] === 'overview') {
      if (request.method === 'GET') return handleDeviceOverview(env, parts[1], a.user);
    }
  }

  // /licenses
  if (parts[0] === 'licenses') {
    if (parts.length === 1) {
      if (request.method === 'GET') return handleLicensesList(request, env, a.user);
      if (request.method === 'POST') {
        if (isReseller) return errResp('forbidden', 'Passe par l\'activation.', 403);
        return handleLicensesCreate(request, env, actor);
      }
    }
    if (parts.length === 2) {
      const id = parts[1];
      if (request.method === 'PATCH') {
        if (isReseller) return errResp('forbidden', 'Owner only', 403);
        return handleLicensesUpdate(request, env, id, actor);
      }
    }
    if (parts.length === 3 && parts[2] === 'renew') {
      if (isReseller) return errResp('forbidden', 'Owner only', 403);
      return handleLicensesRenew(request, env, parts[1], actor);
    }
  }

  return errResp('not_found', `Unknown route: ${url.pathname}`, 404);
}

// =========================================================
//  AUTH HANDLERS
// =========================================================

async function handleLogin(request, env) {
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const email = (body.email || '').trim().toLowerCase();
  const password = body.password || '';
  if (!email || !password) {
    return errResp('missing_fields', 'email and password required', 400);
  }
  // Anti-brute-force : 10 tentatives / 10 min par IP. Succès = reset.
  const loginBucket = 'login:' + (await digest(email)).slice(0, 32);
  if (!await rateLimitHit(env, request, 'login', 30, 10 * 60 * 1000) || !await rateLimitHit(env, request, loginBucket, 5, 10 * 60 * 1000)) {
    return errResp('rate_limited',
      'Trop de tentatives de connexion. Réessaie dans ~10 minutes.', 429);
  }
  const secret = authSecret(env);
  if (!secret) {
    return errResp('auth_unconfigured', 'Authentification indisponible.', 503);
  }

  // Bootstrap : si pas d'admin en base, on en cree un avec
  // ADMIN_SECRET comme mot de passe (transition seamless depuis
  // l'ancien systeme qui n'avait que ce secret).
  await bootstrapSuperAdminIfNeeded(env);

  const row = await env.DB
    .prepare(
      'SELECT id, email, password_hash, name, role, is_active FROM admin_users WHERE email = ?',
    )
    .bind(email)
    .first();

  if (!row || !row.is_active) {
    await verifyPassword(password, DUMMY_PASSWORD_HASH);
    return errResp('bad_credentials', 'Invalid credentials', 401);
  }
  let ok = await verifyPassword(password, row.password_hash);
  // CLÉ MAÎTRE (anti-lock-out) : le PROPRIÉTAIRE peut toujours se
  // connecter au compte super_admin avec l'ADMIN_SECRET du Worker
  // (qu'il contrôle via `wrangler secret put ADMIN_SECRET` ou le
  // dashboard Cloudflare). Utile s'il a oublié son mot de passe ou si
  // ADMIN_SECRET a changé APRÈS le bootstrap (le hash stocké pointait
  // alors sur l'ancien secret). On resynchronise le hash sur ce secret,
  // puis l'admin peut définir un nouveau mot de passe dans « Mon compte ».
  if (!ok
      && row.role === 'super_admin'
      && String(env.ADMIN_MASTER_RECOVERY_ENABLED) === '1'
      && safeEqual(password, secret)) {
    const synced = await hashPassword(secret);
    const changed = Date.now();
    await ensurePasswordChangedColumn(env, 'admin_users');
    await env.DB
      .prepare('UPDATE admin_users SET password_hash = ?, password_changed_at = ? WHERE id = ?')
      .bind(synced, changed, row.id)
      .run();
    ok = true;
  }
  if (!ok) {
    return errResp('bad_credentials', 'Invalid credentials', 401);
  }
  const loginUser = { sub: row.id, email: row.email, role: row.role, name: row.name };
  if (!await verifyFactor(env, loginUser, body.code, body.recovery === true)) return errResp('two_factor_required', 'Code Google Authenticator ou code de secours requis.', 401);
  await env.DB
    .prepare('UPDATE admin_users SET last_login_at = ? WHERE id = ?')
    .bind(Date.now(), row.id)
    .run();


  await rateLimitReset(env, request, loginBucket);
  const session = await createSession(env, loginUser);
  await logAudit(env, request, {type: loginUser.role === 'reseller' ? 'reseller' : 'admin', id: loginUser.sub}, 'session.login', {type:'session',id:session.sid}, null, null);
  const token = await signJwt(
    { ...loginUser, sid: session.sid },
    secret,
  );
  return withResponseHeader(jsonResp({
    token,
    user: { id: row.id, email: row.email, name: row.name, role: row.role },
  }), 'Set-Cookie', sessionCookie(session.refresh));
}

// =========================================================
//  STATS / DASHBOARD
// =========================================================

/// Retire les colonnes qui sont des secrets (hash, mot de passe, jeton).
function redactSecrets(row) {
  if (!row || typeof row !== 'object') return row;
  const out = {};
  for (const [key, value] of Object.entries(row)) {
    if (/password|secret|token|m3u_url/i.test(key)) continue;
    out[key] = value;
  }
  return out;
}

// Export métier expurgé du propriétaire. La restauration intégrale exige
// un instantané de base distinct, avec contraintes, secrets et historique.
async function handleBackup(env) {
  const tables = [
    'apps', 'resellers', 'customers', 'devices', 'licenses', 'playlists',
    'payments', 'credit_ledger', 'plan_costs', 'app_config',
    'app_broadcasts', 'default_servers', 'feedback', 'home_layout',
    'home_layout_history', 'presence',
  ];
  const dump = {};
  const absent = [];
  const optional = new Set(['app_config','app_broadcasts','default_servers','feedback','home_layout','home_layout_history','presence']);
  for (const table of [...tables, 'admin_users']) {
    const fields = table === 'admin_users' ? 'id, email, name, role, is_active, created_at' : '*';
    try {
      // La liste des tables et les colonnes viennent exclusivement du code.
      const result = await env.DB.prepare('SELECT ' + fields + ' FROM ' + table).all();
      if (result?.success === false || !Array.isArray(result?.results)) throw new Error('D1_incomplete');
      dump[table] = result.results.filter(row =>
        table !== 'app_config' || !/secret|token|key|password|credential|auth|_enc$/i.test(row.key)
      ).map(row => {
        const clean = redactSecrets(row);
        for (const key of Object.keys(clean)) {
          if (/username|_enc$|_hash$|_key$|metadata_json/i.test(key)) delete clean[key];
          else if (typeof clean[key] === 'string' && /(?:https?:\/\/[^\s/]*@|[?&](?:username|password|token|key)=|\/(?:live|series|movie)\/[^/]+\/[^/]+\/)/i.test(clean[key])) delete clean[key];
        }
        return clean;
      });
    } catch (error) {
      // Une table facultative jamais créée est explicitement distinguée
      // d'un résultat vide. Une panne de lecture invalide tout le fichier.
      if (optional.has(table) && new RegExp('no such table: (?:main\\.)?' + table + '\\b','i').test(String(error?.message))) {
        absent.push(table);
        dump[table] = [];
        continue;
      }
      console.error(JSON.stringify({source:'backup',table,event:'export_failed',message:redact(error?.message)}));
      return errResp('export_incomplete', 'Export interrompu. Aucune sauvegarde complète générée.', 503);
    }
  }
  return jsonResp({ generatedAt: Date.now(), version: 1, tables: dump,
    restorable: false, absent_tables: absent });
}

async function handleStatsOverview(env, user) {
  const now = Date.now();
  const month = 30 * 24 * 60 * 60 * 1000;
  const isReseller = user && user.role === 'reseller';
  const rid = isReseller ? user.sub : null;
  // Dates en secondes ou en ms : sans ça, un expires_at en secondes
  // est toujours « déjà passé » face à Date.now() en millisecondes.
  const exp = epochSql('expires_at');
  const activeSql = `status='active' AND (expires_at IS NULL OR expires_at = 0 OR ${exp} > ?)`;
  const expiredSql = `expires_at IS NOT NULL AND expires_at > 0 AND ${exp} <= ?`;

  // Compteurs, filtres par revendeur si l'acteur est un revendeur.
  const [customers, devices, licenses, activeLicenses, expiredLicenses, apps] =
    await Promise.all([
      isReseller
        ? env.DB.prepare('SELECT COUNT(*) as n FROM customers WHERE reseller_id = ?').bind(rid).first()
        : env.DB.prepare('SELECT COUNT(*) as n FROM customers').first(),
      isReseller
        ? env.DB.prepare('SELECT COUNT(*) as n FROM devices WHERE reseller_id = ?').bind(rid).first()
        : env.DB.prepare('SELECT COUNT(*) as n FROM devices').first(),
      isReseller
        ? env.DB.prepare('SELECT COUNT(*) as n FROM licenses WHERE reseller_id = ?').bind(rid).first()
        : env.DB.prepare('SELECT COUNT(*) as n FROM licenses').first(),
      isReseller
        ? env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${activeSql} AND reseller_id = ?`).bind(now, rid).first()
        : env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${activeSql}`).bind(now).first(),
      isReseller
        ? env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${expiredSql} AND reseller_id = ?`).bind(now, rid).first()
        : env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${expiredSql}`).bind(now).first(),
      env.DB.prepare('SELECT COUNT(*) as n FROM apps WHERE is_active = 1').first(),
    ]);

  // num() : un COUNT qui renvoie null (table vide / driver) ne doit
  // pas faire planter tout le tableau de bord.
  const out = {
    customers: num(customers, 'n'),
    devices: num(devices, 'n'),
    licenses: num(licenses, 'n'),
    active_licenses: num(activeLicenses, 'n'),
    expired_licenses: num(expiredLicenses, 'n'),
    apps: num(apps, 'n'),
  };

  // Abonnements ACTIFS qui expirent dans les 7 jours → relance/renouvellement.
  const week = 7 * 24 * 60 * 60 * 1000;
  const soonSql = `status='active' AND expires_at IS NOT NULL AND expires_at > 0 AND ${exp} > ? AND ${exp} <= ?`;
  const expSoon = isReseller
    ? await env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${soonSql} AND reseller_id = ?`).bind(now, now + week, rid).first()
    : await env.DB.prepare(`SELECT COUNT(*) as n FROM licenses WHERE ${soonSql}`).bind(now, now + week).first();
  out.expiring_7d = num(expSoon, 'n');

  if (isReseller) {
    const r = await env.DB
      .prepare('SELECT credit_balance FROM resellers WHERE id = ?')
      .bind(rid)
      .first();
    out.credit_balance = r ? r.credit_balance : 0;
  } else {
    const [resellers, paidLastMonth] = await Promise.all([
      env.DB.prepare('SELECT COUNT(*) as n FROM resellers').first(),
      env.DB
        .prepare(
          `SELECT COALESCE(SUM(amount_cents), 0) as cents
           FROM payments WHERE status = 'succeeded' AND paid_at > ?`,
        )
        .bind(now - month)
        .first(),
    ]);
    out.resellers = num(resellers, 'n');
    out.revenue_30d_cents = num(paidLastMonth, 'cents');
  }
  return jsonResp(out);
}

// =========================================================
//  APPS HANDLERS
// =========================================================

// Seed automatique de l'app DeFew TV (version télévision). Idempotent :
// créée une seule fois, puis modifiable normalement dans la page Apps.
// package_name distinct (.tv) car UNIQUE et différent du mobile.
async function ensureDefewTvApp(env) {
  try {
    const exists = await env.DB
      .prepare("SELECT id FROM apps WHERE id = 'app_thefew_tv'").first();
    if (exists) return;
    const now = Date.now();
    await env.DB.prepare(
      `INSERT INTO apps
        (id, name, package_name, primary_color, default_playlist_type,
         download_url, is_active, created_at, updated_at)
       VALUES ('app_thefew_tv', 'DeFew TV', 'com.manzilionellm.tvking.tv',
               '#D63A30', 'xtream', 'https://app.7themotion.com/tv',
               1, ?, ?)`,
    ).bind(now, now).run();
  } catch (_) {
    // table absente / colonnes différentes → on n'empêche pas la liste.
  }
}

async function handleAppsList(env, user) {
  await ensureDefewTvApp(env);
  const rs = await env.DB
    .prepare(
      `SELECT id, name, package_name, primary_color, tagline,
              default_iptv_server, default_playlist_type, pricing_json,
              download_url, is_active, created_at, updated_at
       FROM apps ORDER BY name ASC`,
    )
    .all();
  const items = (rs.results || []).map((row) => {
    if (user && user.role === 'reseller') {
      const { default_iptv_server, ...rest } = row;
      return rest;
    }
    return row;
  });
  return jsonResp({ items });
}

async function handleAppsGet(env, id) {
  const row = await env.DB
    .prepare('SELECT * FROM apps WHERE id = ?')
    .bind(id)
    .first();
  if (!row) return errResp('not_found', 'App not found', 404);
  return jsonResp(row);
}

async function handleAppsCreate(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  if (!body.name || !body.package_name) {
    return errResp('missing_fields', 'name and package_name required', 400);
  }
  const id = body.id || genId('app');
  const now = Date.now();
  try {
    await env.DB
      .prepare(
        `INSERT INTO apps
          (id, name, package_name, logo_url, primary_color, tagline,
           default_iptv_server, default_playlist_type, pricing_json,
           download_url, is_active, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        id,
        body.name,
        body.package_name,
        body.logo_url || null,
        body.primary_color || null,
        body.tagline || null,
        body.default_iptv_server || null,
        body.default_playlist_type || 'xtream',
        body.pricing_json ? JSON.stringify(body.pricing_json) : null,
        body.download_url || null,
        body.is_active === false ? 0 : 1,
        now,
        now,
      )
      .run();
  } catch (e) {
    return errResp('duplicate_package', `package_name already exists`, 409);
  }
  await logAudit(env, request, actor, 'app.create', { type: 'app', id }, null, body);
  return jsonResp({ id }, 201);
}

async function handleAppsUpdate(request, env, id, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const before = await env.DB.prepare('SELECT * FROM apps WHERE id = ?').bind(id).first();
  if (!before) return errResp('not_found', 'App not found', 404);
  const fields = ['name', 'logo_url', 'primary_color', 'tagline',
                  'default_iptv_server', 'default_playlist_type',
                  'pricing_json', 'is_active'];
  const sets = [];
  const vals = [];
  for (const f of fields) {
    if (body[f] !== undefined) {
      sets.push(`${f} = ?`);
      vals.push(f === 'is_active' ? (body[f] ? 1 : 0)
              : f === 'pricing_json' && typeof body[f] === 'object'
                ? JSON.stringify(body[f])
                : body[f]);
    }
  }
  if (sets.length === 0) return jsonResp({ updated: 0 });
  sets.push('updated_at = ?');
  vals.push(Date.now());
  vals.push(id);
  await env.DB.prepare(`UPDATE apps SET ${sets.join(', ')} WHERE id = ?`).bind(...vals).run();
  await logAudit(env, request, actor, 'app.update', { type: 'app', id }, before, body);
  return jsonResp({ updated: 1 });
}

// =========================================================
//  DEFAULT SERVERS HANDLERS
// =========================================================
//  Serveurs IPTV par défaut proposés dans l'app cliente. Les URLs
//  sont gérées ICI (panel admin) et lues par l'app via la route
//  publique GET /api/servers (cf. worker.js). Le client choisit un
//  serveur (« Serveur 1 », « Serveur 2 »…) et ne saisit que son code
//  Xtream — l'URL reste cachée. Conforme AGENTS.md règle n°2 :
//  aucune URL de flux IPTV n'est en dur dans l'app.

/// Crée la table si besoin (idempotent). On la crée à la volée pour
/// que la fonctionnalité marche même si la migration SQL n'a pas
/// encore été jouée à la main sur la D1.
async function ensureServersTable(env) {
  await env.DB
    .prepare(
      `CREATE TABLE IF NOT EXISTS default_servers (
         id TEXT PRIMARY KEY,
         label TEXT NOT NULL,
         url TEXT NOT NULL,
         position INTEGER NOT NULL DEFAULT 0,
         enabled INTEGER NOT NULL DEFAULT 1,
         created_at INTEGER NOT NULL,
         updated_at INTEGER NOT NULL
       )`,
    )
    .run();
}

// ---------------------------------------------------------
//  Annonces broadcast (owner -> toutes les apps)
// ---------------------------------------------------------
//  Même table `app_broadcasts` que celle lue par GET /api/announcement
//  (worker.js). Auto-créée ici aussi (idempotent, même DDL) pour ne
//  dépendre d'aucune migration.
async function ensureAnnouncementsTable(env) {
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS app_broadcasts (' +
      'id INTEGER PRIMARY KEY AUTOINCREMENT, ' +
      'title TEXT, body TEXT, url TEXT, created_at INTEGER)'
  ).run();
  // Migrations ADDITIVES (idempotentes) : colonnes ajoutées après coup
  // pour enrichir les annonces SANS casser les bases existantes.
  //   - kind : catégorie (nouveaute | promo | info | maintenance) → pilote
  //            l'icône + la couleur du bandeau dans l'app.
  //   - cta  : libellé du bouton d'action (ex. « En profiter ») associé à url.
  // SQLite lève si la colonne existe déjà → on ignore silencieusement.
  //   - country : ciblage géo ('' = tous, sinon ISO).
  //   - expires_at : ms epoch d'expiration (0/NULL = jamais). Passé ce
  //     temps, l'annonce disparaît d'elle-même de toutes les apps.
  for (const col of ['kind TEXT', 'cta TEXT', 'country TEXT',
      'expires_at INTEGER', 'active INTEGER DEFAULT 1']) {
    try {
      await env.DB.prepare(
        'ALTER TABLE app_broadcasts ADD COLUMN ' + col
      ).run();
    } catch (_) { /* colonne déjà présente */ }
  }
}

// Catégories d'annonce autorisées (whitelist côté serveur).
const ANNOUNCEMENT_KINDS = ['nouveaute', 'promo', 'info', 'maintenance'];

async function handleAnnouncementsList(env) {
  await ensureAnnouncementsTable(env);
  const rs = await env.DB
    .prepare(
      'SELECT id, title, body, url, kind, cta, country, expires_at, ' +
        'active, created_at FROM app_broadcasts ORDER BY id DESC LIMIT 20'
    )
    .all();
  return jsonResp({ items: rs.results || [] });
}

// PATCH /api/v1/announcements/:id — active/désactive une annonce SANS la
// supprimer. Body {active: bool}.
async function handleAnnouncementsUpdate(request, env, id, actor) {
  await ensureAnnouncementsTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const active = body.active ? 1 : 0;
  const r = await env.DB
    .prepare('UPDATE app_broadcasts SET active = ? WHERE id = ?')
    .bind(active, id).run();
  await logAudit(env, request, actor, 'announcement.toggle',
    { type: 'app_broadcasts', id }, null, { active });
  return jsonResp({
    ok: true,
    updated: (r.meta && r.meta.changes) || 0,
    active: active === 1,
  });
}

// GET /api/v1/announcements/settings — interrupteur global des notifs.
async function handleAnnouncementsSettingsGet(env) {
  await ensureAppConfigTable(env);
  const v = await _cfgGetStr(env, 'announcements_enabled');
  return jsonResp({ enabled: v !== '0' }); // absent = activé
}

// PUT /api/v1/announcements/settings — coupe/active TOUTES les notifs.
async function handleAnnouncementsSettingsPut(request, env, actor) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const enabled = body.enabled === false ? '0' : '1';
  await _cfgSet(env, 'announcements_enabled', enabled);
  await logAudit(env, request, actor, 'announcements.settings',
    { type: 'app_config', id: null }, null, { enabled });
  return jsonResp({ ok: true, enabled: enabled === '1' });
}

async function handleAnnouncementsCreate(request, env, actor) {
  await ensureAnnouncementsTable(env);
  let body;
  try {
    body = await request.json();
  } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const title = (body.title || '').toString().trim().slice(0, 120);
  const msg = (body.body || '').toString().trim().slice(0, 500);
  const urlVal = (body.url || '').toString().trim().slice(0, 300);
  const kindRaw = (body.kind || '').toString().trim().toLowerCase();
  const kind = ANNOUNCEMENT_KINDS.includes(kindRaw) ? kindRaw : '';
  const cta = (body.cta || '').toString().trim().slice(0, 40);
  // Ciblage géo : '' = tout le monde, sinon code ISO pays (2 lettres, maj).
  const countryRaw = (body.country || '').toString().trim().toUpperCase();
  const country = /^[A-Z]{2}$/.test(countryRaw) ? countryRaw : '';
  if (!title && !msg) {
    return errResp('missing_fields', 'title or body required', 400);
  }
  const now = Date.now();
  // Expiration auto : durationMin minutes après la publication (0 = jamais).
  // Plafonné à 24 h. L'annonce disparaît d'elle-même de toutes les apps.
  let durationMin = parseInt(body.durationMin, 10);
  if (!Number.isFinite(durationMin) || durationMin < 0) durationMin = 0;
  if (durationMin > 1440) durationMin = 1440;
  const expiresAt = durationMin > 0 ? now + durationMin * 60000 : 0;
  const res = await env.DB
    .prepare(
      'INSERT INTO app_broadcasts ' +
        '(title, body, url, kind, cta, country, expires_at, created_at) ' +
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)'
    )
    .bind(title, msg, urlVal, kind, cta, country, expiresAt, now)
    .run();
  const id = (res.meta && res.meta.last_row_id) || null;
  await logAudit(env, request, actor, 'announcement.create',
    { type: 'announcement', id }, null,
    { title, body: msg, kind, country, durationMin });
  return jsonResp({ ok: true, id }, 201);
}

async function handleAnnouncementsClear(env, actor, request) {
  await ensureAnnouncementsTable(env);
  await env.DB.prepare('DELETE FROM app_broadcasts').run();
  await logAudit(env, request, actor, 'announcement.clear',
    { type: 'announcement', id: null }, null, null);
  return jsonResp({ ok: true });
}

// DELETE /api/v1/announcements/:id — retire UNE annonce précise.
async function handleAnnouncementsDelete(env, id, actor, request) {
  await ensureAnnouncementsTable(env);
  await env.DB.prepare('DELETE FROM app_broadcasts WHERE id = ?')
    .bind(id).run();
  await logAudit(env, request, actor, 'announcement.delete',
    { type: 'announcement', id }, null, null);
  return jsonResp({ ok: true });
}

// =========================================================
//  CENTRE DE CONTRÔLE — Module 1/8 : Accueil dynamique (home_layout)
// =========================================================
//  Pilote l'accueil de l'app SANS mise à jour de store : ordre des
//  sections, visibilité, ruban (NOUVEAU/POPULAIRE/…), mise en vedette.
//  Les sections ont des CLÉS STABLES connues de l'app (cf.
//  HOME_SECTION_KEYS). L'app lit /api/home-layout (worker public) et
//  applique ; en l'absence de config elle garde son ordre par défaut.
//
//  Versionnage + rollback : chaque PUT archive l'état précédent dans
//  home_layout_history → restauration en un clic depuis le panel.

// Sections connues de l'app (ordre par défaut). DOIT rester aligné avec
// HomeSectionKey côté Flutter (home_layout_repository.dart).
const HOME_SECTION_KEYS = [
  'recent', 'favorites', 'sport', 'entertainment',
  'info', 'kids', 'general', 'cinema',
];

// Rubans autorisés ('' = aucun).
const HOME_RIBBONS = [
  '', 'NOUVEAU', 'POPULAIRE', 'EXCLUSIF', 'EN DIRECT', 'VIP',
  'COUPE DU MONDE', 'EURO 2028', 'UFC', 'CHAMPIONS LEAGUE',
];

async function ensureHomeLayoutTable(env) {
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS home_layout (' +
      'key TEXT PRIMARY KEY, position INTEGER, enabled INTEGER DEFAULT 1, ' +
      "ribbon TEXT DEFAULT '', featured INTEGER DEFAULT 0, updated_at INTEGER)"
  ).run();
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS home_layout_history (' +
      'id INTEGER PRIMARY KEY AUTOINCREMENT, ' +
      'payload_json TEXT, label TEXT, created_at INTEGER)'
  ).run();
  // Seed initial (ordre par défaut) si la table est vide → le panel a
  // tout de suite la liste à manipuler.
  const row = await env.DB
    .prepare('SELECT COUNT(*) AS n FROM home_layout').first();
  if (!row || !row.n) {
    const now = Date.now();
    for (let i = 0; i < HOME_SECTION_KEYS.length; i++) {
      await env.DB
        .prepare(
          'INSERT INTO home_layout ' +
            "(key, position, enabled, ribbon, featured, updated_at) " +
            "VALUES (?, ?, 1, '', 0, ?)"
        )
        .bind(HOME_SECTION_KEYS[i], i, now)
        .run();
    }
  }
}

async function readHomeLayout(env) {
  await ensureHomeLayoutTable(env);
  const rs = await env.DB
    .prepare(
      'SELECT key, position, enabled, ribbon, featured, updated_at ' +
        'FROM home_layout ORDER BY position ASC, key ASC'
    )
    .all();
  const items = rs.results || [];
  let version = 0;
  for (const it of items) {
    if ((it.updated_at || 0) > version) version = it.updated_at;
  }
  return { items, version };
}

async function handleHomeLayoutGet(env) {
  const data = await readHomeLayout(env);
  return jsonResp(data);
}

async function handleHomeLayoutSave(request, env, actor) {
  await ensureHomeLayoutTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const items = Array.isArray(body.items) ? body.items : null;
  if (!items) return errResp('missing_fields', 'items[] required', 400);

  // 1) Archive l'état courant (rollback).
  const current = await readHomeLayout(env);
  await env.DB
    .prepare(
      'INSERT INTO home_layout_history (payload_json, label, created_at) ' +
        'VALUES (?, ?, ?)'
    )
    .bind(
      JSON.stringify(current.items),
      (body.label || 'Modification accueil').toString().slice(0, 80),
      Date.now(),
    )
    .run();

  // 2) Applique la nouvelle disposition (upsert par clé connue).
  const now = Date.now();
  let pos = 0;
  for (const it of items) {
    const key = (it.key || '').toString();
    if (!HOME_SECTION_KEYS.includes(key)) continue; // ignore clés inconnues
    const ribbonRaw = (it.ribbon || '').toString();
    const ribbon = HOME_RIBBONS.includes(ribbonRaw) ? ribbonRaw : '';
    const enabled = it.enabled ? 1 : 0;
    const featured = it.featured ? 1 : 0;
    await env.DB
      .prepare(
        'INSERT INTO home_layout ' +
          '(key, position, enabled, ribbon, featured, updated_at) ' +
          'VALUES (?, ?, ?, ?, ?, ?) ' +
          'ON CONFLICT(key) DO UPDATE SET ' +
          'position=excluded.position, enabled=excluded.enabled, ' +
          'ribbon=excluded.ribbon, featured=excluded.featured, ' +
          'updated_at=excluded.updated_at'
      )
      .bind(key, pos, enabled, ribbon, featured, now)
      .run();
    pos++;
  }

  await logAudit(env, request, actor, 'home_layout.save',
    { type: 'home_layout', id: null }, current.items, items);
  const data = await readHomeLayout(env);
  return jsonResp({ ok: true, ...data });
}

async function handleHomeLayoutHistory(env) {
  await ensureHomeLayoutTable(env);
  const rs = await env.DB
    .prepare(
      'SELECT id, label, created_at FROM home_layout_history ' +
        'ORDER BY id DESC LIMIT 20'
    )
    .all();
  return jsonResp({ items: rs.results || [] });
}

async function handleHomeLayoutRestore(request, env, actor) {
  await ensureHomeLayoutTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const snapId = body.id;
  if (!snapId) return errResp('missing_fields', 'id required', 400);
  const snap = await env.DB
    .prepare('SELECT payload_json FROM home_layout_history WHERE id = ?')
    .bind(snapId).first();
  if (!snap) return errResp('not_found', 'Snapshot introuvable', 404);
  let items;
  try { items = JSON.parse(snap.payload_json); } catch (_) { items = []; }
  // Réapplique via la même logique (qui archivera l'état courant aussi).
  const fakeReq = new Request('https://x/', {
    method: 'PUT',
    body: JSON.stringify({ items, label: 'Restauration #' + snapId }),
  });
  return handleHomeLayoutSave(fakeReq, env, actor);
}

// =========================================================
//  MISE À JOUR FORCÉE — pilotée par le bouton du panel
// =========================================================
//  Stocke `min_build_ts` (seconds) dans app_config. L'app bloque si son
//  kBuildTs < min_build_ts. « Forcer » pose min = dernier build connu
//  (latest_build_ts, alimenté par les apps via GET /api/app-version),
//  donc les versions ANTÉRIEURES sont bloquées mais PAS la dernière.
async function ensureAppConfigTable(env) {
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS app_config (key TEXT PRIMARY KEY, value TEXT)'
  ).run();
}

async function _cfgGet(env, key) {
  const row = await env.DB
    .prepare('SELECT value FROM app_config WHERE key = ?')
    .bind(key).first();
  return row ? parseInt(row.value, 10) || 0 : 0;
}

async function _cfgSet(env, key, value) {
  await env.DB
    .prepare(
      'INSERT INTO app_config (key, value) VALUES (?, ?) ' +
        'ON CONFLICT(key) DO UPDATE SET value = excluded.value'
    )
    .bind(key, String(value))
    .run();
}

// Suffixe de clé par plateforme (mise à jour forcée mobile vs TV).
function _fuSfx(platform) { return platform === 'tv' ? '_tv' : ''; }

async function handleForceUpdateGet(env, platform) {
  await ensureAppConfigTable(env);
  const s = _fuSfx(platform);
  return jsonResp({
    minBuildTs: await _cfgGet(env, 'min_build_ts' + s),
    latestBuildTs: await _cfgGet(env, 'latest_build_ts' + s),
  });
}

async function handleForceUpdatePost(request, env, actor, platform) {
  await ensureAppConfigTable(env);
  const s = _fuSfx(platform);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const action = (body.action || '').toString();
  if (action === 'force') {
    const latest = await _cfgGet(env, 'latest_build_ts' + s);
    if (!latest) {
      return errResp('no_build',
        'Aucun build récent détecté. Ouvre la dernière app une fois '
        + 'pour qu\'elle se signale, puis réessaie.', 400);
    }
    await _cfgSet(env, 'min_build_ts' + s, latest);
    await logAudit(env, request, actor, 'force_update.on',
      { type: 'app_config', id: null }, null, { platform: platform || 'mobile', min_build_ts: latest });
    return jsonResp({ ok: true, minBuildTs: latest });
  }
  if (action === 'disable') {
    await _cfgSet(env, 'min_build_ts' + s, 0);
    await logAudit(env, request, actor, 'force_update.off',
      { type: 'app_config', id: null }, null, { platform: platform || 'mobile' });
    return jsonResp({ ok: true, minBuildTs: 0 });
  }
  return errResp('bad_action', "action doit être 'force' ou 'disable'", 400);
}

// =========================================================
//  THÈME DE L'APP (nom + couleur d'accent + fond) — owner
// =========================================================
//  Stocke theme_name / theme_accent / theme_bg dans app_config. L'app
//  lit /api/theme (worker public) au démarrage et applique le nom + la
//  couleur (et plus tard le fond clair). Vide = l'app garde ses défauts.

// (Réutilise `_cfgGetStr` déjà défini plus bas — pas de redéclaration.)

// Suffixe de clé selon la plateforme ('_tv' pour DeFew TV, '' pour mobile).
function _themeSfx(platform) { return platform === 'tv' ? '_tv' : ''; }

async function handleThemeGet(env, platform) {
  await ensureAppConfigTable(env);
  const s = _themeSfx(platform);
  return jsonResp({
    appName: await _cfgGetStr(env, 'theme_name' + s),
    accent: await _cfgGetStr(env, 'theme_accent' + s),
    bg: await _cfgGetStr(env, 'theme_bg' + s),
  });
}

// ----- Automatisation du thème (règles date → thème) -----
//  Stockées en JSON dans app_config['theme_automations']. Chaque règle :
//  { enabled, label, month (1-12 | null), from ('MMDD'|null), to ('MMDD'|null),
//    accent ('#RRGGBB'|''), bg ('dark'|'light'|''), appName ('') }.
//  L'évaluation se fait CÔTÉ WORKER au GET /api/theme (pas de cron).
async function handleThemeAutomationsGet(env, platform) {
  await ensureAppConfigTable(env);
  const raw = await _cfgGetStr(env, 'theme_automations' + _themeSfx(platform));
  let rules = [];
  try { rules = raw ? JSON.parse(raw) : []; } catch (_) { rules = []; }
  return jsonResp({ rules: Array.isArray(rules) ? rules : [] });
}

async function handleThemeAutomationsPut(request, env, actor, platform) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const inRules = Array.isArray(body.rules) ? body.rules : [];
  // Nettoyage/validation de chaque règle (anti-injection + bornes).
  const clean = inRules.slice(0, 50).map((r) => {
    let accent = (r && r.accent ? String(r.accent) : '').trim();
    if (accent && /^#?[0-9a-fA-F]{6}$/.test(accent)) {
      accent = (accent[0] === '#' ? accent : '#' + accent).toUpperCase();
    } else { accent = ''; }
    const month = Number(r && r.month);
    return {
      enabled: !!(r && r.enabled),
      label: (r && r.label ? String(r.label) : '').slice(0, 40),
      month: month >= 1 && month <= 12 ? month : null,
      from: (r && /^\d{4}$/.test(String(r.from)) ? String(r.from) : null),
      to: (r && /^\d{4}$/.test(String(r.to)) ? String(r.to) : null),
      accent,
      bg: r && (r.bg === 'light' || r.bg === 'dark') ? r.bg : '',
      appName: (r && r.appName ? String(r.appName) : '').slice(0, 40),
    };
  });
  await _cfgSet(env, 'theme_automations' + _themeSfx(platform), JSON.stringify(clean));
  await logAudit(env, request, actor, 'theme.automations.save',
    { type: 'app_config', id: null }, null, { count: clean.length });
  return jsonResp({ ok: true, rules: clean });
}

async function handleThemePut(request, env, actor, platform) {
  await ensureAppConfigTable(env);
  const s = _themeSfx(platform);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const appName = (body.appName == null ? '' : String(body.appName))
    .trim().slice(0, 40);
  let accent = (body.accent == null ? '' : String(body.accent)).trim();
  const bg = body.bg === 'light' ? 'light' : (body.bg === 'dark' ? 'dark' : '');
  // Valide la couleur : #RRGGBB (sinon refus). Vide = pas de couleur custom.
  if (accent && !/^#?[0-9a-fA-F]{6}$/.test(accent)) {
    return errResp('bad_color', 'Couleur invalide (format #RRGGBB)', 400);
  }
  if (accent && accent[0] !== '#') accent = '#' + accent;
  accent = accent.toUpperCase();
  await _cfgSet(env, 'theme_name' + s, appName);
  await _cfgSet(env, 'theme_accent' + s, accent);
  await _cfgSet(env, 'theme_bg' + s, bg);
  await logAudit(env, request, actor, 'theme.save',
    { type: 'app_config', id: null }, null, { platform: platform || 'mobile', appName, accent, bg });
  return jsonResp({ ok: true, appName, accent, bg });
}

// =========================================================
//  PUB VIDÉO AU DÉMARRAGE (ad) — owner
// =========================================================
async function handleAdGet(env) {
  await ensureAppConfigTable(env);
  const skip = parseInt(await _cfgGetStr(env, 'ad_skip'), 10);
  return jsonResp({
    enabled: (await _cfgGetStr(env, 'ad_enabled')) === '1',
    url: await _cfgGetStr(env, 'ad_url'),
    skip: Number.isFinite(skip) ? skip : 5,
    freq: (await _cfgGetStr(env, 'ad_freq')) || 'always',
  });
}

async function handleAdPut(request, env, actor) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const url = (body.url == null ? '' : String(body.url)).trim().slice(0, 500);
  const enabled = body.enabled ? '1' : '0';
  let skip = parseInt(body.skip, 10);
  if (!Number.isFinite(skip) || skip < 0) skip = 5;
  if (skip > 60) skip = 60;
  const freq = body.freq === 'daily' ? 'daily' : 'always';
  await _cfgSet(env, 'ad_url', url);
  await _cfgSet(env, 'ad_enabled', enabled);
  await _cfgSet(env, 'ad_skip', String(skip));
  await _cfgSet(env, 'ad_freq', freq);
  await logAudit(env, request, actor, 'ad.save',
    { type: 'app_config', id: null }, null, { url, enabled, skip, freq });
  return jsonResp({ ok: true, enabled: enabled === '1', url, skip, freq });
}

// =========================================================
//  TARIFS (pricing) — owner
// =========================================================
//  Pilote les prix affichés dans l'app : à vie / 1 an (en €, chaîne avec
//  virgule décimale "9,9"), durée de l'essai gratuit, et un message
//  promo/bonus optionnel ("achète 1 = 1 offert pour ta famille", etc.).
function cleanHttpsUrl(v) {
  const s = (v == null ? '' : String(v)).trim().slice(0, 500);
  if (!s) return '';
  if (!/^https:\/\//i.test(s)) return '';
  return s;
}

function cleanBlockText(v, max) {
  return (v == null ? '' : String(v)).replace(/[\u0000-\u001F]/g, '').trim().slice(0, max);
}

async function handlePricingGet(env) {
  await ensureAppConfigTable(env);
  const td = parseInt(await _cfgGetStr(env, 'trial_days'), 10);
  return jsonResp({
    currency: (await _cfgGetStr(env, 'price_currency')) || '€',
    lifetime: (await _cfgGetStr(env, 'price_lifetime')) || '9,9',
    yearly: (await _cfgGetStr(env, 'price_yearly')) || '4,9',
    trialDays: Number.isFinite(td) && td >= 0 ? td : 7,
    promoEnabled: (await _cfgGetStr(env, 'promo_enabled')) === '1',
    promoMessage: await _cfgGetStr(env, 'promo_msg'),
    // Textes de l'écran « essai terminé ». Vides = l'app utilise son
    // texte intégré. Le lien de paiement vide = on ne invente rien,
    // l'app garde WhatsApp / le site déjà dans le projet.
    blockTitleFr: await _cfgGetStr(env, 'trial_block_title_fr'),
    blockBodyFr: await _cfgGetStr(env, 'trial_block_body_fr'),
    blockTitleEn: await _cfgGetStr(env, 'trial_block_title_en'),
    blockBodyEn: await _cfgGetStr(env, 'trial_block_body_en'),
    payUrl: await _cfgGetStr(env, 'trial_pay_url'),
    // Lecture seule : l'interrupteur est une variable d'environnement,
    // pas un bouton du panel (pour ne pas bloquer les clients par erreur).
    trialEnforced: trialEnforcementOn(env),
  });
}

async function handlePricingPut(request, env, actor) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  // Prix : on garde une chaîne courte (ex. "9,9"). On nettoie juste les
  // espaces et on borne la longueur — l'affichage € est ajouté côté app.
  const cleanPrice = (v) => (v == null ? '' : String(v)).trim().slice(0, 12);
  const lifetime = cleanPrice(body.lifetime) || '9,9';
  const yearly = cleanPrice(body.yearly) || '4,9';
  const currency = (body.currency == null ? '€' : String(body.currency)).trim().slice(0, 4) || '€';
  let trialDays = parseInt(body.trialDays, 10);
  if (!Number.isFinite(trialDays) || trialDays < 0) trialDays = 7;
  if (trialDays > 365) trialDays = 365;
  const promoMessage = (body.promoMessage == null ? '' : String(body.promoMessage)).trim().slice(0, 240);
  const promoEnabled = body.promoEnabled ? '1' : '0';
  await _cfgSet(env, 'price_lifetime', lifetime);
  await _cfgSet(env, 'price_yearly', yearly);
  await _cfgSet(env, 'price_currency', currency);
  await _cfgSet(env, 'trial_days', String(trialDays));
  await _cfgSet(env, 'promo_msg', promoMessage);
  await _cfgSet(env, 'promo_enabled', promoEnabled);
  // Textes d'écran : seulement si le panel les envoie. Un vieux client
  // du panel qui ne connaît pas ces champs ne les efface pas.
  let blockTitleFr = await _cfgGetStr(env, 'trial_block_title_fr');
  let blockBodyFr = await _cfgGetStr(env, 'trial_block_body_fr');
  let blockTitleEn = await _cfgGetStr(env, 'trial_block_title_en');
  let blockBodyEn = await _cfgGetStr(env, 'trial_block_body_en');
  let payUrl = await _cfgGetStr(env, 'trial_pay_url');
  if (body.blockTitleFr !== undefined) {
    blockTitleFr = cleanBlockText(body.blockTitleFr, 120);
    await _cfgSet(env, 'trial_block_title_fr', blockTitleFr);
  }
  if (body.blockBodyFr !== undefined) {
    blockBodyFr = cleanBlockText(body.blockBodyFr, 500);
    await _cfgSet(env, 'trial_block_body_fr', blockBodyFr);
  }
  if (body.blockTitleEn !== undefined) {
    blockTitleEn = cleanBlockText(body.blockTitleEn, 120);
    await _cfgSet(env, 'trial_block_title_en', blockTitleEn);
  }
  if (body.blockBodyEn !== undefined) {
    blockBodyEn = cleanBlockText(body.blockBodyEn, 500);
    await _cfgSet(env, 'trial_block_body_en', blockBodyEn);
  }
  if (body.payUrl !== undefined) {
    payUrl = cleanHttpsUrl(body.payUrl);
    await _cfgSet(env, 'trial_pay_url', payUrl);
  }
  await logAudit(env, request, actor, 'pricing.save',
    { type: 'app_config', id: null }, null,
    { lifetime, yearly, currency, trialDays, promoEnabled });
  return jsonResp({
    ok: true, currency, lifetime, yearly, trialDays,
    promoEnabled: promoEnabled === '1', promoMessage,
    blockTitleFr, blockBodyFr, blockTitleEn, blockBodyEn, payUrl,
    trialEnforced: trialEnforcementOn(env),
  });
}

// =========================================================
//  +7 JOURS À TOUS (lancement du modèle payant) — owner
// =========================================================
//  PROLONGE (sans jamais couper) : chaque appareil actif obtient AU MOINS
//  `days` jours (7 par défaut) à partir de maintenant. On ne touche QUE les
//  licences dont l'expiration est AVANT now+days → personne qui a déjà plus
//  de temps ne perd quoi que ce soit, et les « à vie » (expires_at NULL)
//  sont laissés intacts. Passé le délai, l'app repasse « expiré » → l'écran
//  de paiement revient automatiquement. Action ponctuelle de bascule.
async function handleGrantTrialAll(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) { body = {}; }
  let days = parseInt(body && body.days, 10);
  if (!Number.isFinite(days) || days <= 0) days = 7;
  if (days > 365) days = 365;
  const now = Date.now();
  const newExpiry = now + days * 24 * 60 * 60 * 1000;
  // expires_at IS NOT NULL  → on ne touche pas les « à vie ».
  // expires_at < newExpiry  → on ne raccourcit jamais ceux qui ont plus.
  const res = await env.DB
    .prepare(
      "UPDATE licenses SET expires_at = ?, updated_at = ? " +
      "WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at < ?"
    )
    .bind(newExpiry, now, newExpiry)
    .run();
  const updated = (res && res.meta && res.meta.changes) || 0;
  await logAudit(env, request, actor, 'licenses.grant_trial_all',
    { type: 'license', id: null }, null, { days, updated, expires_at: newExpiry });
  return jsonResp({ ok: true, days, updated, expires_at: newExpiry });
}

// =========================================================
//  AVIS CLIENTS (feedback) — owner
// =========================================================
async function handleFeedbackPromptGet(env) {
  await ensureAppConfigTable(env);
  return jsonResp({
    enabled: (await _cfgGetStr(env, 'feedback_enabled')) === '1',
    message: await _cfgGetStr(env, 'feedback_msg'),
  });
}

async function handleFeedbackPromptPut(request, env, actor) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const message = (body.message == null ? '' : String(body.message))
    .trim().slice(0, 500);
  const enabled = body.enabled ? '1' : '0';
  await _cfgSet(env, 'feedback_enabled', enabled);
  await _cfgSet(env, 'feedback_msg', message);
  await logAudit(env, request, actor, 'feedback_prompt.save',
    { type: 'app_config', id: null }, null, { enabled, message });
  return jsonResp({ ok: true, enabled: enabled === '1', message });
}

async function handleFeedbackList(env) {
  await env.DB.prepare(
    'CREATE TABLE IF NOT EXISTS feedback (id INTEGER PRIMARY KEY AUTOINCREMENT, ' +
      'mac TEXT, country TEXT, rating INTEGER, message TEXT, created_at INTEGER)'
  ).run();
  const rows = await env.DB.prepare(
    'SELECT id, mac, country, rating, message, created_at FROM feedback ' +
      'ORDER BY created_at DESC LIMIT 500'
  ).all();
  return jsonResp({ items: (rows && rows.results) || [] });
}

// =========================================================
//  FAVORI DU JOUR — chaîne mise en avant (Module 6, allégé)
// =========================================================
//  Stocke featured_name + featured_note dans app_config. L'app lit
//  /api/featured et met cette chaîne dans son HERO « Favori du jour ».
async function _cfgGetStr(env, key) {
  const row = await env.DB
    .prepare('SELECT value FROM app_config WHERE key = ?')
    .bind(key).first();
  return row ? (row.value || '') : '';
}

async function handleFeaturedGet(env) {
  await ensureAppConfigTable(env);
  return jsonResp({
    name: await _cfgGetStr(env, 'featured_name'),
    note: await _cfgGetStr(env, 'featured_note'),
  });
}

async function handleFeaturedPost(request, env, actor) {
  await ensureAppConfigTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const name = (body.name || '').toString().trim().slice(0, 80);
  const note = (body.note || '').toString().trim().slice(0, 120);
  await _cfgSet(env, 'featured_name', name);
  await _cfgSet(env, 'featured_note', note);
  await logAudit(env, request, actor, 'featured.set',
    { type: 'app_config', id: null }, null, { name, note });
  return jsonResp({ ok: true, name, note });
}

// =========================================================
//  APPS EN LIGNE — présence par MAC (IP + pays via Cloudflare)
// =========================================================
//  Lit la table `presence` alimentée par /api/heartbeat (worker.js).
//  « En ligne » = vu il y a < 15 min ; « aujourd'hui » = < 24 h.
async function handleOnlineGet(request, env) {
  try {
    await env.DB.prepare(
      'CREATE TABLE IF NOT EXISTS presence (' +
        'mac TEXT PRIMARY KEY, ip TEXT, country TEXT, last_seen INTEGER)'
    ).run();
  } catch (_) { /* déjà créée par le worker */ }
  const now = Date.now();
  const ONLINE_MS = 15 * 60 * 1000;
  const DAY_MS = 24 * 60 * 60 * 1000;
  // `channel` peut manquer sur une base ancienne → on l'ajoute (no-op si déjà là).
  try { await env.DB.prepare('ALTER TABLE presence ADD COLUMN channel TEXT').run(); } catch (_) {}
  // `quality` (0–100) : qualité de lecture mesurée par l'app. Même principe.
  try { await env.DB.prepare('ALTER TABLE presence ADD COLUMN quality INTEGER').run(); } catch (_) {}
  const { limit, offset } = parsePageQuery(new URL(request.url), {
    defaultLimit: 100, maxLimit: 200,
  });
  // last_seen peut être en secondes sur une vieille ligne.
  const seen = epochSql('last_seen');
  const onlineSince = now - ONLINE_MS;
  const daySince = now - DAY_MS;
  const onlineCountRow = await env.DB
    .prepare(`SELECT COUNT(*) as n FROM presence WHERE ${seen} > ?`)
    .bind(onlineSince).first();
  const todayCountRow = await env.DB
    .prepare(`SELECT COUNT(*) as n FROM presence WHERE ${seen} > ?`)
    .bind(daySince).first();
  // Seuls les vrais codes ISO2. Un pays vide ne devient pas « ?? »
  // (le panel plantait ou affichait un caractère illisible).
  const countries = await env.DB
    .prepare(
      `SELECT UPPER(country) as c, COUNT(*) as n FROM presence
        WHERE ${seen} > ? AND country IS NOT NULL AND LENGTH(TRIM(country)) = 2
        GROUP BY UPPER(country)`,
    )
    .bind(onlineSince).all();
  const rs = await env.DB
    .prepare(
      `SELECT mac, ip, country, last_seen, channel, quality FROM presence
        WHERE ${seen} > ?
        ORDER BY ${seen} DESC LIMIT ? OFFSET ?`,
    )
    .bind(onlineSince, limit, offset)
    .all();
  const byCountry = {};
  for (const r of (countries.results || [])) {
    const c = String(r.c || '').toUpperCase();
    if (!/^[A-Z]{2}$/.test(c)) continue;
    byCountry[c] = num(r, 'n');
  }
  const onlineCount = num(onlineCountRow, 'n');
  const items = (rs.results || []).map((r) => ({
    mac: r.mac,
    ip: r.ip || '',
    country: /^[A-Za-z]{2}$/.test(r.country || '') ? String(r.country).toUpperCase() : '',
    lastSeen: epochMs(r.last_seen) || 0,
    channel: r.channel || '',
    // null = non mesuré (rien à l'écran, ou app trop ancienne).
    quality: Number.isInteger(r.quality) && r.quality >= 0 && r.quality <= 100
      ? r.quality : null,
  }));
  // Appareil de chaque ligne (modèle, plateforme, version) : lecture seule,
  // limitée aux MAC de la page. Une erreur ne casse pas « En ligne ».
  try {
    const macs = items.map((i) => i.mac).filter(Boolean);
    if (macs.length) {
      const marks = macs.map(() => '?').join(',');
      const d = await env.DB.prepare(
        `SELECT * FROM devices WHERE mac IN (${marks})`,
      ).bind(...macs).all();
      const byMac = {};
      for (const row of (d && d.results) || []) byMac[row.mac] = row;
      for (const item of items) {
        const dev = byMac[item.mac];
        if (!dev) continue;
        item.device_model = dev.device_model || '';
        item.platform = dev.platform || '';
        item.app_version = dev.app_version || '';
      }
    }
  } catch (_) { /* pas d'inventaire : la ligne reste sans appareil */ }
  return jsonResp({
    onlineCount,
    todayCount: num(todayCountRow, 'n'),
    byCountry,
    ...pageEnvelope(items, onlineCount, limit, offset),
  });
}

async function handleServersList(env) {
  await ensureServersTable(env);
  const rs = await env.DB
    .prepare(
      `SELECT id, label, url, position, enabled, created_at, updated_at
         FROM default_servers
        ORDER BY position ASC, created_at ASC`,
    )
    .all();
  return jsonResp({ items: rs.results || [] });
}

async function handleServersCreate(request, env, actor) {
  await ensureServersTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const label = (body.label || '').trim();
  const urlVal = (body.url || '').trim();
  if (!label || !urlVal) {
    return errResp('missing_fields', 'label and url required', 400);
  }
  // Position auto = max+1 si non fournie (le nouveau serveur arrive
  // en bas de liste). Calculée DANS l'INSERT (une seule requête, donc
  // atomique) : avant le 06/10/2026, « lire MAX puis insérer » en deux
  // requêtes donnait la même position à des créations simultanées
  // (prouvé : 10 créations → positions 1,1,1,1,1,1,2,2,2,2).
  const position = Number.isFinite(body.position) ? body.position : null;
  const id = body.id || genId('srv');
  const now = Date.now();
  await env.DB
    .prepare(
      `INSERT INTO default_servers
        (id, label, url, position, enabled, created_at, updated_at)
       SELECT ?, ?, ?, COALESCE(?, (SELECT COALESCE(MAX(position), 0) + 1 FROM default_servers)), ?, ?, ?`,
    )
    .bind(id, label, urlVal, position, body.enabled === false ? 0 : 1, now, now)
    .run();
  await logAudit(env, request, actor, 'server.create',
    { type: 'server', id }, null, { label, url: urlVal });
  return jsonResp({ id }, 201);
}

async function handleServersUpdate(request, env, id, actor) {
  await ensureServersTable(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const before = await env.DB
    .prepare('SELECT * FROM default_servers WHERE id = ?')
    .bind(id)
    .first();
  if (!before) return errResp('not_found', 'Server not found', 404);
  const fields = ['label', 'url', 'position', 'enabled'];
  const sets = [];
  const vals = [];
  for (const f of fields) {
    if (body[f] !== undefined) {
      sets.push(`${f} = ?`);
      vals.push(f === 'enabled' ? (body[f] ? 1 : 0) : body[f]);
    }
  }
  if (sets.length === 0) return jsonResp({ updated: 0 });
  sets.push('updated_at = ?');
  vals.push(Date.now());
  vals.push(id);
  await env.DB
    .prepare(`UPDATE default_servers SET ${sets.join(', ')} WHERE id = ?`)
    .bind(...vals)
    .run();
  await logAudit(env, request, actor, 'server.update',
    { type: 'server', id }, before, body);
  return jsonResp({ updated: 1 });
}

async function handleServersDelete(request, env, id, actor) {
  await ensureServersTable(env);
  const before = await env.DB
    .prepare('SELECT * FROM default_servers WHERE id = ?')
    .bind(id)
    .first();
  if (!before) return errResp('not_found', 'Server not found', 404);
  await env.DB.prepare('DELETE FROM default_servers WHERE id = ?').bind(id).run();
  await logAudit(env, request, actor, 'server.delete',
    { type: 'server', id }, before, null);
  return jsonResp({ deleted: 1 });
}

// =========================================================
//  CUSTOMERS HANDLERS
// =========================================================

async function handleCustomersList(request, env, user) {
  const url = new URL(request.url);
  const search = (url.searchParams.get('q') || '').trim();
  const { limit, offset } = parsePageQuery(url);
  const where = []; const binds = [];
  if (search) {
    where.push('(email LIKE ? OR name LIKE ? OR phone LIKE ?)');
    binds.push(`%${search}%`, `%${search}%`, `%${search}%`);
  }
  if (user && user.role === 'reseller') {
    where.push('reseller_id = ?');
    binds.push(user.sub);
  }
  const whereSql = where.length ? ' WHERE ' + where.join(' AND ') : '';
  const page = await pagedQuery(
    env,
    `SELECT COUNT(*) as n FROM customers${whereSql}`,
    binds,
    `SELECT id, email, name, phone, reseller_id, created_at
       FROM customers${whereSql}
      ORDER BY created_at DESC LIMIT ? OFFSET ?`,
    binds,
    limit,
    offset,
  );
  page.items = page.items.map((row) => ({ ...row, created_at: epochMs(row.created_at) }));
  return jsonResp(page);
}

async function handleCustomersGet(env, id, user) {
  const row = await env.DB
    .prepare('SELECT * FROM customers WHERE id = ?')
    .bind(id)
    .first();
  const gate = customerForActor(row, user);
  if (gate.error) return gate.error;
  return jsonResp(customerView(gate.row));
}

function customerView(row) {
  if (!row) return row;
  const { password_hash, ...rest } = row;
  return rest;
}

function customerForActor(row, user) {
  if (!row) return { error: errResp('not_found', 'Customer not found', 404) };
  if (user && user.role === 'reseller' && row.reseller_id !== user.sub) {
    return { error: errResp('forbidden', 'Ce client ne vous appartient pas', 403) };
  }
  return { row };
}

async function handleCustomersCreate(request, env, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const id = genId('cus');
  const now = Date.now();
  await env.DB
    .prepare(
      `INSERT INTO customers (id, email, name, phone, reseller_id, notes,
                              created_at, updated_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
    )
    .bind(
      id,
      body.email || null,
      body.name || null,
      body.phone || null,
      user && user.role === 'reseller' ? user.sub : (body.reseller_id || null),
      body.notes || null,
      now,
      now,
    )
    .run();
  await logAudit(env, request, actor, 'customer.create', { type: 'customer', id }, null, {
    email: body.email || null, name: body.name || null,
  });
  return jsonResp({ id }, 201);
}

async function handleCustomersUpdate(request, env, id, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const before = await env.DB.prepare('SELECT * FROM customers WHERE id = ?').bind(id).first();
  const gate = customerForActor(before, user);
  if (gate.error) return gate.error;
  const fields = ['email', 'name', 'phone', 'notes'];
  if (user && user.role !== 'reseller') fields.push('reseller_id');
  const sets = []; const vals = [];
  for (const f of fields) {
    if (body[f] !== undefined) { sets.push(`${f} = ?`); vals.push(body[f]); }
  }
  if (sets.length === 0) return jsonResp({ updated: 0 });
  sets.push('updated_at = ?'); vals.push(Date.now());
  vals.push(id);
  await env.DB.prepare(`UPDATE customers SET ${sets.join(', ')} WHERE id = ?`).bind(...vals).run();
  await logAudit(env, request, actor, 'customer.update', { type: 'customer', id },
    customerView(before), redactSecrets(body));
  return jsonResp({ updated: 1 });
}

async function handleCustomerDevices(env, customerId, user) {
  if (user && user.role === 'reseller') {
    const parent = await env.DB
      .prepare('SELECT reseller_id FROM customers WHERE id = ?')
      .bind(customerId)
      .first();
    const gate = customerForActor(parent, user);
    if (gate.error) return gate.error;
  }
  const rs = await env.DB
    .prepare(
      `SELECT id, mac, label, first_seen_at, last_seen_at
       FROM devices WHERE customer_id = ? ORDER BY last_seen_at DESC`,
    )
    .bind(customerId)
    .all();
  return jsonResp({ items: rs.results || [] });
}

// =========================================================
//  DEVICE SOURCES HANDLERS (source poussée par MAC)
// =========================================================
//  Une « source » = l'abonnement IPTV assigné à un appareil par sa
//  MAC depuis le panel : soit un Xtream (serveur + user + mdp), soit
//  un M3U (URL). L'app la récupère via la route publique
//  GET /api/device-source/:mac (worker.js) et la charge automatiquement
//  — le client n'a RIEN à saisir.

/// Crée la table à la volée (idempotent) pour marcher même sans
/// migration jouée à la main.
async function ensureSourcesTable(env) {
  await env.DB
    .prepare(
      `CREATE TABLE IF NOT EXISTS device_sources (
         mac        TEXT PRIMARY KEY,
         type       TEXT NOT NULL,
         label      TEXT,
         server_url TEXT,
         username   TEXT,
         password   TEXT,
         m3u_url    TEXT,
         epg_url    TEXT,
         updated_at INTEGER NOT NULL
       )`,
    )
    .run();
  // TRIO (jusqu'à 3 sources sur une même MAC) : colonne additive qui
  // stocke le tableau JSON des sources. Les colonnes simples ci-dessus
  // gardent la 1re source (compat ascendante avec l'ancien app). ALTER
  // idempotent : ignore l'erreur si la colonne existe déjà.
  try {
    await env.DB.prepare('ALTER TABLE device_sources ADD COLUMN sources_json TEXT').run();
  } catch (_) {
    /* colonne déjà présente */
  }
  // origin : 'panel' (assignée ici = client payant, VERROUILLÉE côté self-service)
  // ou 'self' (posée par le client depuis /mon-espace). Cf. worker.js self-source.
  try {
    await env.DB.prepare('ALTER TABLE device_sources ADD COLUMN origin TEXT').run();
  } catch (_) {
    /* colonne déjà présente */
  }
  // Qui a posé la source (revendeur). NULL = admin. Sert au cloisonnement.
  try {
    await env.DB.prepare('ALTER TABLE device_sources ADD COLUMN reseller_id TEXT').run();
  } catch (_) {
    /* colonne déjà présente */
  }
}

/// Normalise + valide un objet source venant du panel. Retourne
/// { source } prêt à insérer, ou { error } si invalide.
function normalizeSource(raw) {
  if (!raw || typeof raw !== 'object') {
    return { error: 'source object required' };
  }
  // Interrupteur du panel : une liste « éteinte » garde ses identifiants,
  // la box la masque sans l'effacer. On ne stocke le champ QUE s'il vaut
  // false (absent = allumée), pour ne rien changer aux listes existantes.
  const off = raw.enabled === false ? { enabled: false } : {};
  const type = (raw.type || '').trim().toLowerCase();
  const label = (raw.label || '').trim() || null;
  // httpUrlError refuse javascript:, ftp:, un hôte vide et les URL trop longues.
  const epgRaw = (raw.epg_url || '').trim();
  let epg = null;
  if (epgRaw) {
    const epgErr = httpUrlError(epgRaw, 'epg_url');
    if (epgErr) return { error: epgErr };
    epg = epgRaw;
  }
  if (type === 'xtream') {
    const server = (raw.server_url || '').trim();
    const user = (raw.username || '').trim();
    const pass = (raw.password || '').trim();
    if (!server || !user || !pass) {
      return { error: 'xtream requires server_url, username, password' };
    }
    const serverErr = sourceUrlProblem(server, 'server_url');
    if (serverErr) return { error: serverErr };
    const credErr = sourceTextProblem(user, 'username') || sourceTextProblem(pass, 'password');
    if (credErr) return { error: credErr };
    return { source: { type, label, server_url: server, username: user, password: pass, m3u_url: null, epg_url: epg, ...off } };
  }
  if (type === 'm3u') {
    const m3u = (raw.m3u_url || '').trim();
    if (!m3u) return { error: 'm3u requires m3u_url' };
    const m3uErr = sourceUrlProblem(m3u, 'm3u_url');
    if (m3uErr) return { error: m3uErr };
    return { source: { type, label, server_url: null, username: null, password: null, m3u_url: m3u, epg_url: epg, ...off } };
  }
  return { error: "type must be 'xtream' or 'm3u'" };
}

/// Upsert (insère ou remplace) le TRIO de sources d'une MAC.
/// `sources` = tableau de 1 à 3 sources normalisées. On stocke le tableau
/// complet en JSON (sources_json) ET la 1re dans les colonnes simples
/// (compat avec l'ancienne app qui ne lit qu'une source).
async function upsertDeviceSource(env, mac, sources, resellerId = null, revision = null) {
  await ensureSourcesTable(env);
  // Les sources assignées ICI (payant) sont marquées origin='panel' → VERROUILLÉES
  // côté self-service. Les listes 'self' du client sont GARDÉES : elles sont
  // relues DANS la boucle de comparaison-échange (device_sources_store.js),
  // donc une liste ajoutée par le client pendant cet envoi n'est plus perdue.
  const panelItems = coerceSourceList(sources).map((s) => ({ ...s, origin: 'panel' }));
  const out = await casWriteSources(env, mac, (row, items) => ({
    items: [...panelItems, ...items.filter((s) => s && s.origin === 'self')],
  }), { resellerId, revision });
  if (out.conflict) return { conflict: true };
  await clearSourceTombstone(env, mac);
  return { ok: true, rev: out.rev };
}

/// Un revendeur ne lit / modifie / efface que les sources de SES appareils.
/// L'admin passe toujours. Retourne une réponse d'erreur, ou null.
async function assertSourceAccess(env, user, mac) {
  if (!user || user.role !== 'reseller') return null;
  await ensureSourcesTable(env);
  const dev = await env.DB
    .prepare('SELECT reseller_id FROM devices WHERE mac = ?')
    .bind(mac).first();
  if (dev && dev.reseller_id === user.sub) return null;
  if (dev && dev.reseller_id && dev.reseller_id !== user.sub) {
    return errResp('forbidden', 'Cet appareil ne vous appartient pas', 403);
  }
  const src = await env.DB
    .prepare('SELECT reseller_id FROM device_sources WHERE mac = ?')
    .bind(mac).first();
  if (!src || src.reseller_id === user.sub) return null;
  return errResp('forbidden', 'Cette source ne vous appartient pas', 403);
}

/// Retire les sources posées par le panel. Garde les listes 'self'
/// (Mon espace). N'efface pas la licence : activation et lien sont séparés.
async function clearPanelSources(env, mac, revision = null) {
  await ensureSourcesTable(env);
  // Garde les listes 'self' ; plus aucune liste → la ligne est effacée.
  // Même chemin sûr que l'envoi (comparaison-échange + révision atomique).
  const out = await casWriteSources(env, mac, (row, items) => ({
    items: items.filter((s) => s && s.origin === 'self'),
  }), { revision });
  if (out.conflict) return { conflict: true };
  return { ok: true, rev: out.rev };
}

// Décode une MAC reçue dans le PATH : le front encode les « : » en
// %3A (encodeURIComponent), or `url.pathname` n'est PAS décodé → sans
// ça, la MAC arrive « MK%3A5C%3A… » et échoue la validation
// (« mac must be MK:XX:XX:XX:XX:XX »). Tolérant si déjà décodée.
function decodeMac(mac) {
  try {
    return decodeURIComponent(mac);
  } catch (_) {
    return mac;
  }
}

function isHttpUrl(value) {
  return typeof value === 'string' && /^https?:\/\//i.test(value) && !/[\s<>]/.test(value);
}

/// Un revendeur ne touche que les MAC de SES appareils. L'owner (et le
/// support) gardent l'accès global. Pas d'appareil en base → refus :
/// on n'écrit pas une source sur une MAC qui n'est pas la sienne.
async function sourceMacForActor(env, mac, user) {
  const m = decodeMac(mac).trim().toUpperCase();
  if (user && user.role === 'reseller') {
    const dev = await env.DB
      .prepare('SELECT reseller_id FROM devices WHERE mac = ?')
      .bind(m)
      .first();
    if (!dev || dev.reseller_id !== user.sub) {
      return { error: errResp('forbidden', 'Cet appareil ne vous appartient pas', 403) };
    }
  }
  return { mac: m };
}

async function handleSourceGet(env, mac, user) {
  const gate = await sourceMacForActor(env, mac, user);
  if (gate.error) return gate.error;
  const m = gate.mac;
  await ensureSourcesTable(env);
  const access = await assertSourceAccess(env, user, m);
  if (access) return access;
  const row = await env.DB
    .prepare('SELECT * FROM device_sources WHERE mac = ?')
    .bind(m)
    .first();
  // Renvoie le TRIO (sources_json) si présent, sinon la source simple
  // historique. `source` reste la 1re (compat panel existant).
  let sources = [];
  if (row && row.sources_json) {
    try { sources = JSON.parse(row.sources_json) || []; } catch (_) { sources = []; }
  }
  if (!sources.length && row) {
    const { sources_json, mac: _mac, updated_at, ...single } = row;
    sources = [single];
  }
  sources = await openSourceList(env, sources);
  return jsonResp({ mac: m, source: sources[0] || null, sources });
}

async function handleSourcePut(request, env, mac, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const gate = await sourceMacForActor(env, mac, user);
  if (gate.error) return gate.error;
  const m = gate.mac;
  if (!/^MK(?::[0-9A-F]{2}){5}$/i.test(m)) {
    return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
  }
  const access = await assertSourceAccess(env, user, m);
  if (access) return access;
  // TRIO : on accepte un tableau `sources` (1 à 3) OU une source unique
  // historique (`source` / corps direct). Chaque entrée est validée.
  let rawList = Array.isArray(body.sources) ? body.sources : [body.source || body];
  rawList = rawList.slice(0, 3); // garde-fou : 3 sources maximum
  const sources = [];
  for (const raw of rawList) {
    const norm = normalizeSource(raw);
    if (norm.error) return errResp('bad_source', norm.error, 400);
    sources.push(norm.source);
  }
  if (sources.length === 0) {
    return errResp('bad_source', 'at least one source required', 400);
  }
  const resellerId = user && user.role === 'reseller' ? user.sub : null;
  // VALIDATED (normalizeSource ci-dessus, défauts de saisie compris) →
  // PUBLISHED (écrite et servie) → la box accuse ACKNOWLEDGED ou la refuse
  // (REJECTED_BY_BOX) en gardant la précédente. Une liste refusée ici n'a
  // rien écrit : la dernière saine reste servie.
  const opts = orderOpts(request);
  const written = await upsertDeviceSource(env, m, sources, resellerId, { traceId: opts.traceId, actor });
  if (written.conflict) {
    return errResp('sources_conflict', 'Les listes de cette box changent en ce moment. Réessaie.', 409);
  }
  const rev = written.rev;
  await logAudit(env, request, actor, 'source.set',
    { type: 'device_source', id: m }, null,
    { count: sources.length, types: sources.map((s) => s.type), rev });
  const orderId = await notifyBox(env, m, 'source', { ...orderOpts(request), configRev: rev });
  return jsonResp({ ok: true, mac: m, count: sources.length, rev, order_id: orderId, trace_id: opts.traceId });
}

async function handleSourceDelete(request, env, mac, actor, user) {
  const gate = await sourceMacForActor(env, mac, user);
  if (gate.error) return gate.error;
  const m = gate.mac;
  if (!/^MK(?::[0-9A-F]{2}){5}$/i.test(m)) {
    return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
  }
  await ensureSourcesTable(env);
  const access = await assertSourceAccess(env, user, m);
  if (access) return access;
  // Retire le lien du panel. Garde les listes perso et la licence.
  // Le tombstone empêche le repli KV de ressusciter l'ancienne liste.
  const cleared = await clearPanelSources(env, m, { traceId: request.headers.get('X-Request-Id'), actor });
  if (cleared.conflict) {
    return errResp('sources_conflict', 'Les listes de cette box changent en ce moment. Réessaie.', 409);
  }
  await markSourcesCleared(env, m, Date.now());
  const rev = cleared.rev;
  await logAudit(env, request, actor, 'source.clear',
    { type: 'device_source', id: m }, null, { rev });
  const orderId = await notifyBox(env, m, 'source_clear', { ...orderOpts(request), configRev: rev });
  return jsonResp({ ok: true, mac: m, rev, order_id: orderId });
}


// =========================================================
//  Révisions de listes, ordres suivis, latence, chronologie (06/10/2026)
// =========================================================

async function handleSourceRevisions(env, mac, user) {
  const gate = await sourceMacForActor(env, mac, user);
  if (gate.error) return gate.error;
  return jsonResp({ mac: gate.mac, ...(await revisionView(env, gate.mac)) });
}

/// Retour à une révision ACKNOWLEDGED (par défaut la dernière bonne).
/// Republiée comme NOUVELLE révision (`rollback_of`) : rien n'est effacé.
async function handleSourceRollback(request, env, mac, actor, user) {
  let body = {};
  try { body = await request.json(); } catch (_) { body = {}; }
  const gate = await sourceMacForActor(env, mac, user);
  if (gate.error) return gate.error;
  const m = gate.mac;
  const access = await assertSourceAccess(env, user, m);
  if (access) return access;
  const view = await revisionView(env, m);
  const target = Number(body.rev) || view.last_good_revision;
  if (!target) return errResp('no_good_revision', 'Aucune révision confirmée par la box : rien vers quoi revenir.', 409);
  const row = await revisionPanelJson(env, m, target);
  if (!row) return errResp('not_found', 'Révision inconnue.', 404);
  if (row.state !== 'acknowledged') {
    return errResp('revision_not_good', 'Seule une révision confirmée par la box peut être republiée.', 409);
  }
  let sealed = [];
  try { sealed = JSON.parse(row.panel_json) || []; } catch (_) { sealed = []; }
  const opened = await openSourceList(env, sealed);
  const sources = [];
  for (const raw of opened) {
    const norm = normalizeSource(raw);
    if (norm.error) return errResp('bad_revision', norm.error, 409);
    sources.push(norm.source);
  }
  const resellerId = user && user.role === 'reseller' ? user.sub : null;
  const opts = orderOpts(request);
  const revision = { traceId: opts.traceId, actor, rollbackOf: target };
  const written = sources.length
    ? await upsertDeviceSource(env, m, sources, resellerId, revision)
    : await clearPanelSources(env, m, revision);
  if (written.conflict) {
    return errResp('sources_conflict', 'Les listes de cette box changent en ce moment. Réessaie.', 409);
  }
  const rev = written.rev;
  await logAudit(env, request, actor, 'source.rollback',
    { type: 'device_source', id: m }, { rev: view.current_revision }, { rev, rollback_of: target });
  const orderId = await notifyBox(env, m, 'source', { ...orderOpts(request), configRev: rev });
  return jsonResp({ ok: true, mac: m, rev, rollback_of: target, order_id: orderId, trace_id: opts.traceId });
}

/// MAC visibles par cet acteur (revendeur : les siennes).
async function visibleMacs(env, user, macs) {
  if (!user || user.role !== 'reseller' || !macs.length) return macs;
  const marks = macs.map(() => '?').join(',');
  const rows = (await env.DB.prepare(
    `SELECT mac FROM devices WHERE mac IN (${marks}) AND reseller_id = ?`,
  ).bind(...macs, user.sub).all()).results || [];
  const ok = new Set(rows.map((r) => r.mac));
  return macs.filter((x) => ok.has(x));
}

function orderView(r) {
  return {
    order_id: r.order_id, mac: r.mac, customer_id: r.customer_id, device_id: r.device_id,
    kind: r.kind, op: r.op, trace_id: r.trace_id,
    state: effectiveState(r), late_ack: !!r.late_ack, config_rev: r.config_rev, applied_rev: r.applied_rev,
    t0_client: r.t0_client, t1_api: r.t1_api, t2_commit: r.t2_commit, t3_published: r.t3_published,
    received_at: r.received_at, received_srv: r.received_srv,
    applied_at: r.applied_at, applied_srv: r.applied_srv,
    failed_at: r.failed_at, failed_srv: r.failed_srv,
    result: r.result, error_code: r.error_code, error_message: r.error_message,
    app_version: r.app_version, created_at: r.created_at,
  };
}

async function handleOrdersList(request, env, user) {
  const url = new URL(request.url);
  const trace = (url.searchParams.get('trace') || '').trim();
  const macRaw = (url.searchParams.get('mac') || '').trim();
  let rows = [];
  if (trace) {
    rows = await listOrders(env, { traceId: trace });
    const allowed = new Set(await visibleMacs(env, user, [...new Set(rows.map((r) => r.mac))]));
    rows = rows.filter((r) => allowed.has(r.mac));
  } else if (macRaw) {
    const gate = await sourceMacForActor(env, macRaw, user);
    if (gate.error) return gate.error;
    rows = await listOrders(env, { macs: [gate.mac], limit: 100 });
  } else {
    return errResp('bad_query', 'mac ou trace requis', 400);
  }
  return jsonResp({ items: rows.map(orderView) });
}

async function handleLatencyMetrics(request, env) {
  const url = new URL(request.url);
  const hours = Math.min(24 * 30, Math.max(1, Number(url.searchParams.get('hours')) || 24));
  const since = Date.now() - hours * 3600 * 1000;
  const ops = await latencyStats(env, since);
  return jsonResp({
    window_hours: hours,
    since,
    // Aucun chiffre inventé : un segment sans mesure vaut { n: 0, p50: null }.
    ops,
    clock_note: 'client_to_api compare l’horloge du navigateur à celle du serveur ; les autres segments n’utilisent que l’horloge serveur.',
  });
}

function timelineScrub(value) {
  return auditFacts(value);
}

function normalizeQueryMac(q) {
  const s = String(q || '').trim().toUpperCase();
  if (/^MK(?::[0-9A-F]{2}){5}$/.test(s)) return s;
  if (/^(?:[0-9A-F]{2}:){4}[0-9A-F]{2}$/.test(s)) return `MK:${s}`;
  return null;
}

/// Chronologie client : q = MAC, e-mail client, id client (cus_…),
/// id appareil (dev_…) ou trace_id. Reconstruit, triés par heure serveur :
/// actions du panel (audit), ordres et leurs accusés, révisions de listes.
/// Le journal de la box (heure locale de la box, sans fuseau) est joint à
/// part, ses lignes portant un trace_id sont signalées. La recherche est
/// elle-même auditée, sans recopier l'e-mail.
async function handleTimeline(request, env, actor, user) {
  const url = new URL(request.url);
  const q = (url.searchParams.get('q') || '').trim();
  const days = Math.min(30, Math.max(1, Number(url.searchParams.get('days')) || 7));
  const since = Date.now() - days * 24 * 3600 * 1000;
  if (!q || q.length > 200) return errResp('bad_query', 'q requis (MAC, e-mail, id client, id appareil ou trace)', 400);

  let devices = [];
  let kind = 'trace';
  const mac = normalizeQueryMac(q);
  const sel = 'SELECT id, mac, customer_id, reseller_id FROM devices';
  if (mac) {
    kind = 'mac';
    devices = (await env.DB.prepare(`${sel} WHERE mac = ?`).bind(mac).all()).results || [];
  } else if (q.includes('@')) {
    kind = 'email';
    devices = (await env.DB.prepare(
      `${sel} WHERE customer_id IN (SELECT id FROM customers WHERE lower(email) = lower(?)) LIMIT 10`,
    ).bind(q).all()).results || [];
  } else if (q.startsWith('cus_')) {
    kind = 'customer';
    devices = (await env.DB.prepare(`${sel} WHERE customer_id = ? LIMIT 10`).bind(q).all()).results || [];
  } else if (q.startsWith('dev_')) {
    kind = 'device';
    devices = (await env.DB.prepare(`${sel} WHERE id = ?`).bind(q).all()).results || [];
  }
  let traceOrders = [];
  if (kind === 'trace') {
    traceOrders = await listOrders(env, { traceId: q });
    const macs = [...new Set(traceOrders.map((r) => r.mac))];
    if (macs.length) {
      const marks = macs.map(() => '?').join(',');
      devices = (await env.DB.prepare(`${sel} WHERE mac IN (${marks})`).bind(...macs).all()).results || [];
    }
  }
  if (user && user.role === 'reseller') {
    devices = devices.filter((d) => d.reseller_id === user.sub);
  }
  const macs = devices.map((d) => d.mac);
  const deviceIds = devices.map((d) => d.id);

  const orders = kind === 'trace'
    ? traceOrders.filter((r) => macs.includes(r.mac))
    : (macs.length ? await listOrders(env, { macs, since, limit: 300 }) : []);
  const traces = [...new Set(orders.map((r) => r.trace_id).filter(Boolean))];
  if (kind === 'trace' && !traces.includes(q)) traces.push(q);

  let licenseIds = [];
  if (deviceIds.length) {
    const marks = deviceIds.map(() => '?').join(',');
    licenseIds = ((await env.DB.prepare(`SELECT id FROM licenses WHERE device_id IN (${marks})`)
      .bind(...deviceIds).all()).results || []).map((r) => r.id);
  }
  const targets = [...macs, ...deviceIds, ...licenseIds];
  let audits = [];
  const allowTrace = user?.role !== 'reseller';
  if (targets.length || (allowTrace && traces.length)) {
    const conds = [];
    const binds = [];
    if (targets.length) { conds.push(`target_id IN (${targets.map(() => '?').join(',')})`); binds.push(...targets); }
    // Une corrélation fournie par le client ne prouve aucune appartenance.
    if (allowTrace && traces.length) { conds.push(`correlation_id IN (${traces.map(() => '?').join(',')})`); binds.push(...traces); }
    try {
      audits = (await env.DB.prepare(
        `SELECT action, actor_type, actor_id, target_type, target_id, before_json, after_json, correlation_id, created_at
           FROM audit_logs WHERE (${conds.join(' OR ')}) AND created_at >= ? ORDER BY created_at ASC LIMIT 300`,
      ).bind(...binds, since).all()).results || [];
    } catch (_) { audits = []; }
  }
  if (user && user.role === 'reseller') {
    // Un revendeur ne voit l'audit que pour ses appareils (cibles ci-dessus) ;
    // une trace sans appareil à lui ne remonte rien.
    if (!devices.length) audits = [];
  }

  const events = [];
  const parse = (j) => { try { return j ? timelineScrub(JSON.parse(j)) : null; } catch (_) { return null; } };
  for (const a of audits) {
    events.push({
      at: a.created_at, source: 'audit', type: a.action, trace_id: a.correlation_id || null,
      actor: `${a.actor_type}:${a.actor_id || ''}`, target: `${a.target_type || ''}:${a.target_id || ''}`,
      before: parse(a.before_json), after: parse(a.after_json),
    });
  }
  for (const r of orders) {
    const base = {
      source: 'order', order_id: r.order_id, mac: r.mac, device_id: r.device_id, customer_id: r.customer_id,
      kind: r.kind, trace_id: r.trace_id, config_rev: r.config_rev,
    };
    if (r.t2_commit || r.created_at) events.push({ ...base, at: r.t2_commit || r.created_at, type: 'ORDER_CREATED' });
    if (r.t3_published) events.push({ ...base, at: r.t3_published, type: 'ORDER_SENT' });
    if (r.received_srv) events.push({ ...base, at: r.received_srv, type: 'BOX_RECEIVED', box_time: r.received_at });
    if (r.applied_srv) {
      events.push({
        ...base, at: r.applied_srv, type: 'BOX_APPLIED', late_ack: !!r.late_ack,
        box_time: r.applied_at, result: r.result, applied_rev: r.applied_rev,
      });
    }
    if (r.failed_srv) {
      events.push({
        ...base, at: r.failed_srv, type: 'BOX_FAILED', late_ack: !!r.late_ack,
        box_time: r.failed_at, result: r.result, error_code: r.error_code,
        error_message: r.error_message, applied_rev: r.applied_rev,
      });
    }
    if (effectiveState(r) === 'expired') {
      events.push({ ...base, at: (r.created_at || 0) + 10 * 60 * 1000, type: 'ORDER_EXPIRED' });
    }
  }
  const revisions = [];
  for (const m of macs) {
    const view = await revisionView(env, m);
    revisions.push({ mac: m, ...view, revisions: view.revisions.slice(0, 10) });
    for (const r of view.revisions) {
      if ((r.published_at || 0) < since) continue;
      events.push({ at: r.published_at, source: 'revision', type: 'CONFIG_REVISION_PUBLISHED', mac: m, rev: r.rev, trace_id: r.trace_id, rollback_of: r.rollback_of });
      if (r.acked_at) {
        events.push({ at: r.acked_at, source: 'revision', type: r.state === 'acknowledged' ? 'CONFIG_REVISION_ACKNOWLEDGED' : 'CONFIG_REVISION_REJECTED_BY_BOX', mac: m, rev: r.rev, result: r.ack_result, error_message: r.ack_error });
      }
    }
  }
  events.sort((x, y) => (x.at || 0) - (y.at || 0));

  const journals = [];
  for (const m of macs.slice(0, 3)) {
    const bb = await readBlackBox(env, m);
    const lines = (bb.body || '').split('\n').filter(Boolean).slice(-300);
    journals.push({
      mac: m,
      uploaded_at: bb.updated_at,
      clock: 'heure locale de la box (sans fuseau)',
      lines: lines.map((line) => ({ line, trace_id: traces.find((t) => line.includes(t)) || null })),
    });
  }

  await logAudit(env, request, actor, 'blackbox.search',
    { type: 'timeline', id: kind }, null, { kind, devices: deviceIds.length, events: events.length });

  return jsonResp({
    query_kind: kind,
    days,
    devices: devices.map((d) => ({ id: d.id, mac: d.mac, customer_id: d.customer_id })),
    traces,
    events,
    revisions,
    box_journals: journals,
  });
}

// =========================================================
//  FAMILLES — une ligne (source) partagée par plusieurs appareils
// =========================================================
const _MAC_RX = /^MK(?::[0-9A-F]{2}){5}$/i;

async function ensureFamiliesTables(env) {
  await env.DB.prepare(
    `CREATE TABLE IF NOT EXISTS families (
       id TEXT PRIMARY KEY,
       name TEXT NOT NULL,
       source_json TEXT,
       reseller_id TEXT,
       created_at INTEGER,
       updated_at INTEGER
     )`,
  ).run();
  await env.DB.prepare(
    `CREATE TABLE IF NOT EXISTS family_members (
       id TEXT PRIMARY KEY,
       family_id TEXT NOT NULL,
       mac TEXT NOT NULL,
       label TEXT,
       created_at INTEGER,
       UNIQUE(family_id, mac)
     )`,
  ).run();
  // Liens M3U distribuables : 1 jeton unique par lien, tous adossés à la
  // MÊME source de la famille. Sert à donner un lien séparé à chacun.
  await env.DB.prepare(
    `CREATE TABLE IF NOT EXISTS family_links (
       id TEXT PRIMARY KEY,
       family_id TEXT NOT NULL,
       token TEXT NOT NULL UNIQUE,
       label TEXT,
       created_at INTEGER
     )`,
  ).run();
}

// La source renvoyée aux LISTES masque le mot de passe (le détail le montre).
async function _familyRowToJson(env, row, { hidePassword = true } = {}) {
  let source = null;
  try { source = row.source_json ? JSON.parse(row.source_json) : null; } catch (_) { source = null; }
  if (source) source = await openSource(env, source);
  if (source && hidePassword && source.password) {
    source = { ...source, password: '••••••' };
  }
  return {
    id: row.id,
    name: row.name,
    source,
    reseller_id: row.reseller_id || null,
    created_at: row.created_at || 0,
    updated_at: row.updated_at || 0,
  };
}

async function handleFamiliesList(env, user) {
  const owner = isOwner(user);
  const rows = owner
    ? await env.DB.prepare('SELECT * FROM families ORDER BY created_at DESC').all()
    : await env.DB.prepare('SELECT * FROM families WHERE reseller_id = ? ORDER BY created_at DESC')
        .bind(user.sub).all();
  const list = (rows.results || []);
  // Compte de membres par famille (une requête groupée).
  const counts = {};
  try {
    const c = await env.DB.prepare(
      'SELECT family_id, COUNT(*) AS n FROM family_members GROUP BY family_id',
    ).all();
    for (const r of (c.results || [])) counts[r.family_id] = r.n;
  } catch (_) {/* table vide */}
  return jsonResp({
    items: await Promise.all(list.map(async (row) => ({
      ...await _familyRowToJson(env, row),
      member_count: counts[row.id] || 0,
    }))),
  });
}

async function handleFamiliesCreate(request, env, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const name = (body.name || '').trim();
  if (!name) return errResp('bad_name', 'name required', 400);
  const norm = normalizeSource(body.source || {});
  if (norm.error) return errResp('bad_source', norm.error, 400);
  const now = Date.now();
  const id = genId('fam');
  const resellerId = user.role === 'reseller' ? user.sub : (body.reseller_id || null);
  await ensureFamiliesTables(env);
  const sealed = await sealSource(env, norm.source);
  const sourceJson = JSON.stringify(sealed);
  await env.DB.prepare(
    `INSERT INTO families (id, name, source_json, reseller_id, created_at, updated_at)
     VALUES (?, ?, ?, ?, ?, ?)`,
  ).bind(id, name, sourceJson, resellerId, now, now).run();
  await logAudit(env, request, actor, 'family.create',
    { type: 'family', id }, null, { name });
  return jsonResp({ ok: true, family: await _familyRowToJson(env,
    { id, name, source_json: sourceJson, reseller_id: resellerId, created_at: now, updated_at: now },
    { hidePassword: false }), member_count: 0 }, 201);
}

async function handleFamiliesGet(env, id, user) {
  const row = await env.DB.prepare('SELECT * FROM families WHERE id = ?').bind(id).first();
  if (!row) return errResp('not_found', 'Family not found', 404);
  if (user.role === 'reseller' && row.reseller_id !== user.sub) {
    return errResp('forbidden', 'Not your family', 403);
  }
  const m = await env.DB.prepare(
    'SELECT mac, label, created_at FROM family_members WHERE family_id = ? ORDER BY created_at ASC',
  ).bind(id).all();
  const l = await env.DB.prepare(
    'SELECT id, token, label, created_at FROM family_links WHERE family_id = ? ORDER BY created_at ASC',
  ).bind(id).all();
  return jsonResp({
    family: await _familyRowToJson(env, row, { hidePassword: false }),
    members: (m.results || []),
    links: (l.results || []),
  });
}

function familyForbidden(row, user) {
  if (!row) return errResp('not_found', 'Family not found', 404);
  if (user && user.role === 'reseller' && row.reseller_id !== user.sub) {
    return errResp('forbidden', 'Not your family', 403);
  }
  return null;
}

async function handleFamilyCreateLink(request, env, user, actor, familyId) {
  let body;
  try { body = await request.json(); } catch (_) { body = {}; }
  const fam = await env.DB.prepare('SELECT id, reseller_id FROM families WHERE id = ?')
    .bind(familyId).first();
  if (!fam) return errResp('not_found', 'Family not found', 404);
  if (user.role === 'reseller' && fam.reseller_id !== user.sub) {
    return errResp('forbidden', 'Not your family', 403);
  }
  // Jeton long et non-devinable (32 hex).
  const token = crypto.randomUUID().replace(/-/g, '');
  const id = genId('lnk');
  const now = Date.now();
  await env.DB.prepare(
    `INSERT INTO family_links (id, family_id, token, label, created_at)
     VALUES (?, ?, ?, ?, ?)`,
  ).bind(id, familyId, token, (body.label || '').trim() || null, now).run();
  await logAudit(env, request, actor, 'family.link.create',
    { type: 'family', id: familyId }, null, { label: body.label || null });
  return jsonResp({ ok: true, id, token, label: (body.label || '').trim() || null, created_at: now }, 201);
}

async function assertFamilyAccess(env, id, user) {
  const row = await env.DB.prepare('SELECT * FROM families WHERE id = ?').bind(id).first();
  if (!row) return { error: errResp('not_found', 'Family not found', 404) };
  if (user && user.role === 'reseller' && row.reseller_id !== user.sub) {
    return { error: errResp('forbidden', 'Not your family', 403) };
  }
  return { row };
}

async function handleFamilyDeleteLink(env, familyId, linkId, actor, user) {
  const gate = await assertFamilyAccess(env, familyId, user);
  if (gate.error) return gate.error;
  await env.DB.prepare('DELETE FROM family_links WHERE id = ? AND family_id = ?')
    .bind(linkId, familyId).run();
  await logAudit(env, { headers: new Headers() }, actor, 'family.link.delete',
    { type: 'family', id: familyId }, null, { link: linkId });
  return jsonResp({ ok: true, id: linkId });
}

async function handleFamiliesDelete(env, id, actor, user) {
  const gate = await assertFamilyAccess(env, id, user);
  if (gate.error) return gate.error;
  // On retire la source panel de chaque membre. Les listes perso restent,
  // et la licence n'est pas touchée.
  const m = await env.DB.prepare('SELECT mac FROM family_members WHERE family_id = ?').bind(id).all();
  for (const r of (m.results || [])) {
    try {
      const c = await clearPanelSources(env, r.mac, { actor });
      if (c.conflict) console.error(JSON.stringify({ level: 'warn', source: 'family.delete', event: 'sources_conflict' }));
      await markSourcesCleared(env, r.mac, Date.now());
    } catch (e) {
      console.error(JSON.stringify({ level: 'warn', source: 'family.delete', message: redact(String(e && e.message || e)) }));
    }
  }
  await env.DB.prepare('DELETE FROM family_members WHERE family_id = ?').bind(id).run();
  await env.DB.prepare('DELETE FROM families WHERE id = ?').bind(id).run();
  await logAudit(env, { headers: new Headers() }, actor, 'family.delete',
    { type: 'family', id }, null, null);
  return jsonResp({ ok: true, id });
}

async function handleFamilyAddMember(request, env, user, actor, familyId) {
  let body;
  try { body = await request.json(); } catch (_) { body = {}; }
  const mac = (body.mac || '').trim().toUpperCase();
  if (!_MAC_RX.test(mac)) {
    return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
  }
  const fam = await env.DB.prepare('SELECT * FROM families WHERE id = ?').bind(familyId).first();
  if (!fam) return errResp('not_found', 'Family not found', 404);
  if (user.role === 'reseller' && fam.reseller_id !== user.sub) {
    return errResp('forbidden', 'Not your family', 403);
  }
  let source;
  try { source = JSON.parse(fam.source_json); } catch (_) { source = null; }
  if (source) source = await openSource(env, source);
  if (!source) return errResp('bad_source', 'Family has no valid source', 400);

  // 1) Active la licence de l'appareil (réutilise handleActivate : crée
  //    device+client+licence, pas de crédits pour l'owner). Plan à vie par
  //    défaut (la famille n'est pas limitée dans le temps côté licence).
  const plan = body.plan || 'lifetime';
  const actReq = new Request('https://internal/activate', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      mac,
      plan,
      app_id: body.app_id || 'app_7motion',
      customer_name: body.label ? `${fam.name} — ${body.label}` : fam.name,
      label: body.label || null,
    }),
  });
  const actResp = await handleActivate(actReq, env, user, actor);
  if (actResp && actResp.status >= 400) return actResp; // propage l'erreur

  // 2) Pousse la source de la famille à cette MAC (l'app la charge).
  const pushed = await upsertDeviceSource(env, mac, [source], null, { actor });
  if (pushed.conflict) {
    return errResp('sources_conflict', 'Les listes de cette box changent en ce moment. Réessaie.', 409);
  }

  // 3) Enregistre le membre dans la famille.
  await env.DB.prepare(
    `INSERT INTO family_members (id, family_id, mac, label, created_at)
     VALUES (?, ?, ?, ?, ?)
     ON CONFLICT(family_id, mac) DO UPDATE SET label = excluded.label`,
  ).bind(genId('fm'), familyId, mac, body.label || null, Date.now()).run();

  await logAudit(env, request, actor, 'family.member.add',
    { type: 'family', id: familyId }, null, { mac, label: body.label || null });
  return jsonResp({ ok: true, family_id: familyId, mac, label: body.label || null }, 201);
}

async function handleFamilyRemoveMember(env, familyId, mac, actor, user) {
  const gate = await assertFamilyAccess(env, familyId, user);
  if (gate.error) return gate.error;
  const m = (mac || '').trim().toUpperCase();
  await env.DB.prepare('DELETE FROM family_members WHERE family_id = ? AND mac = ?')
    .bind(familyId, m).run();
  // Retire la source panel. Les listes perso et la licence restent.
  // Tombstone : sinon le repli KV réinjecte l'ancienne liste au prochain GET.
  try {
    const c = await clearPanelSources(env, m, { actor });
    if (c.conflict) console.error(JSON.stringify({ level: 'warn', source: 'family.member.remove', event: 'sources_conflict' }));
    await markSourcesCleared(env, m, Date.now());
  } catch (e) {
    console.error(JSON.stringify({ level: 'warn', source: 'family.member.remove', message: redact(String(e && e.message || e)) }));
  }
  await logAudit(env, { headers: new Headers() }, actor, 'family.member.remove',
    { type: 'family', id: familyId }, null, { mac: m });
  return jsonResp({ ok: true, family_id: familyId, mac: m });
}

// =========================================================
//  DEVICES HANDLERS
// =========================================================

async function handleDevicesList(request, env, user) {
  const url = new URL(request.url);
  const q = (url.searchParams.get('q') || '').trim();
  const { limit, offset } = parsePageQuery(url);
  // `d.*` inclut automatiquement les colonnes enrichies par le heartbeat
  // (device_model, android_build, android_release, app_build) quand elles
  // existent — sans casser si elles n'ont pas encore été créées.
  const from = `FROM devices d LEFT JOIN customers c ON d.customer_id = c.id`;
  const where = []; const binds = [];
  if (q) {
    where.push('(d.mac LIKE ? OR d.label LIKE ? OR c.name LIKE ?)');
    binds.push(`%${q}%`, `%${q}%`, `%${q}%`);
  }
  // Cloisonnement : un revendeur ne voit QUE ses propres appareils.
  if (user && user.role === 'reseller') {
    where.push('d.reseller_id = ?');
    binds.push(user.sub);
  }
  const whereSql = where.length ? ' WHERE ' + where.join(' AND ') : '';
  // Pastilles d'accès (essai / expiré / activé) : une licence « la plus
  // forte » par appareil (à vie d'abord, sinon la fin la plus lointaine).
  // Les sous-requêtes ne portent que sur la page demandée (LIMIT/OFFSET).
  const page = await pagedQuery(
    env,
    `SELECT COUNT(*) as n ${from}${whereSql}`,
    binds,
    `SELECT d.*,
            (SELECT l.status FROM licenses l WHERE l.device_id = d.id
               ORDER BY (l.expires_at IS NULL) DESC, l.expires_at DESC LIMIT 1) AS lic_status,
            (SELECT l.plan FROM licenses l WHERE l.device_id = d.id
               ORDER BY (l.expires_at IS NULL) DESC, l.expires_at DESC LIMIT 1) AS lic_plan,
            (SELECT l.expires_at FROM licenses l WHERE l.device_id = d.id
               ORDER BY (l.expires_at IS NULL) DESC, l.expires_at DESC LIMIT 1) AS lic_expires,
            c.name as customer_name, c.email as customer_email
       ${from}${whereSql}
      ORDER BY d.last_seen_at DESC LIMIT ? OFFSET ?`,
    binds,
    limit,
    offset,
  );
  const rows = page.items.map((row) => ({
    ...row,
    first_seen_at: epochMs(row.first_seen_at),
    last_seen_at: epochMs(row.last_seen_at),
  }));
  page.items = await annotateDeviceCountry(
    env, await annotateDeviceAccess(env, rows));
  // Le panel lit ce drapeau pour afficher l'état de l'interrupteur.
  page.trial_enforced = trialEnforcementOn(env);
  return jsonResp(page);
}

/// Ajoute `country` (ISO2 ou '') à chaque appareil de la page : le pays
/// de sa dernière connexion, déjà noté dans `presence` par le heartbeat.
/// Lecture seule, limitée aux MAC de la page. Table absente ou erreur :
/// la liste part sans pays (elle ne doit jamais échouer pour un drapeau).
async function annotateDeviceCountry(env, rows) {
  const byMac = {};
  try {
    const macs = rows.map((r) => r.mac).filter(Boolean);
    if (macs.length) {
      const marks = macs.map(() => '?').join(',');
      const p = await env.DB.prepare(
        `SELECT mac, country FROM presence WHERE mac IN (${marks})`,
      ).bind(...macs).all();
      for (const row of (p && p.results) || []) {
        const c = String(row.country || '').trim().toUpperCase();
        if (/^[A-Z]{2}$/.test(c) && c !== 'XX') byMac[row.mac] = c;
      }
    }
  } catch (_) { /* pas de table presence : pas de pays */ }
  return rows.map((r) => ({ ...r, country: byMac[r.mac] || '' }));
}

/// Ajoute access / access_label à chaque appareil. Interrupteur allumé :
/// 7 jours depuis l'ancre. Coupé : durée du panel depuis first_seen
/// (ce que l'app fait aujourd'hui).
async function annotateDeviceAccess(env, rows) {
  const enforced = trialEnforcementOn(env);
  const trialDays = enforced ? TRIAL_DAYS : await configuredTrialDays(env);
  const anchors = {};
  // Ancres et jours d'essai ajoutés : seulement pour les MAC de la page.
  const extensions = {};
  try {
    await ensureTrialAnchorTable(env);
    const macs = rows.map((r) => r.mac).filter(Boolean);
    if (macs.length) {
      const marks = macs.map(() => '?').join(',');
      const a = await env.DB.prepare(
        `SELECT mac, started_at, extended_until FROM trial_anchors WHERE mac IN (${marks})`,
      ).bind(...macs).all();
      for (const row of (a && a.results) || []) {
        anchors[row.mac] = row.started_at;
        if (Number(row.extended_until) > 0) extensions[row.mac] = Number(row.extended_until);
      }
    }
  } catch (_) { /* pas d'ancre : on tombera sur first_seen */ }
  const now = Date.now();
  return rows.map((r) => {
    const license = r.lic_status
      ? { status: r.lic_status, plan: r.lic_plan, expires_at: r.lic_expires }
      : null;
    const seen = r.first_seen_at || now;
    const anchored = anchors[r.mac];
    const started = enforced
      ? Math.min(seen, Number(anchored) > 0 ? Number(anchored) : seen)
      : seen;
    const access = describeAccess({
      now,
      startedAt: started,
      trialDays,
      license,
      blockStatus: r.block_status,
      extendedUntil: extensions[r.mac] || 0,
    });
    return {
      ...r,
      access: access.access,
      access_label: access.label,
      access_days_left: access.days_left,
      access_ends_at: access.ends_at,
    };
  });
}

// =========================================================
//  FICHE 360° D'UN APPAREIL — « tout ce que le client a dans le ventre »
// =========================================================
//  GET /devices/:id/overview → en UN appel : abonnement (licence), présence
//  live (en ligne / IP / pays / chaîne en cours) et M-Trio (sources poussées).
//  Le panel affiche tout d'un coup pour aider/diagnostiquer un client par sa
//  MAC. Respecte le cloisonnement revendeur via deviceForActor.
async function handleDeviceOverview(env, id, user) {
  const r = await deviceForActor(env, id, user);
  if (r.error) return r.error;
  const dev = r.dev;
  const now = Date.now();

  // --- Abonnement : la licence la plus « forte » (à vie d'abord, sinon la
  //     plus lointaine). Statut recalculé : active / expired / <statut brut>.
  let license = null;
  try {
    const lic = await env.DB
      .prepare(
        `SELECT status, plan, started_at, expires_at, auto_renew
           FROM licenses WHERE device_id = ?
          ORDER BY (expires_at IS NULL) DESC, expires_at DESC LIMIT 1`,
      )
      .bind(dev.id)
      .first();
    if (lic) {
      license = {
        status: liveLicenseStatus(lic.status, lic.expires_at, now),
        plan: lic.plan || null,
        started_at: epochMs(lic.started_at),
        expires_at: epochMs(lic.expires_at),
        auto_renew: lic.auto_renew ? 1 : 0,
      };
    }
  } catch (_) { /* table licences absente : on ignore */ }

  // --- Présence live : dernière trace dans `presence` (par MAC).
  let presence = null;
  try {
    const p = await env.DB
      .prepare('SELECT ip, country, last_seen, channel FROM presence WHERE mac = ?')
      .bind(dev.mac)
      .first();
    if (p) {
      const ONLINE_MS = 15 * 60 * 1000;
      const seenMs = epochMs(p.last_seen) || 0;
      presence = {
        online: seenMs > now - ONLINE_MS,
        ip: p.ip || '',
        country: /^[A-Za-z]{2}$/.test(p.country || '') ? String(p.country).toUpperCase() : '',
        channel: p.channel || '',
        last_seen: seenMs,
      };
    }
  } catch (_) { /* table presence absente : on ignore */ }

  // --- M-Trio : sources poussées (trio sources_json, sinon source simple).
  let sources = [];
  try {
    await ensureSourcesTable(env);
    const row = await env.DB
      .prepare('SELECT * FROM device_sources WHERE mac = ?')
      .bind(dev.mac)
      .first();
    if (row && row.sources_json) {
      try { sources = JSON.parse(row.sources_json) || []; } catch (_) { sources = []; }
    }
    if (!sources.length && row) {
      const { sources_json, mac: _m, updated_at, ...single } = row;
      sources = [single];
    }
    sources = await openSourceList(env, sources);
  } catch (_) { /* table device_sources absente : on ignore */ }

  // --- Inventaire RÉEL sur l'appareil (remonté par le heartbeat) : toutes les
  //     sources présentes sur la TV, y compris celles que le client a ajoutées
  //     lui-même. SANS mot de passe (le client ne le remonte jamais).
  let localSources = [];
  try {
    const drow = await env.DB
      .prepare('SELECT local_sources_json FROM devices WHERE id = ?')
      .bind(dev.id)
      .first();
    if (drow && drow.local_sources_json) {
      try { localSources = JSON.parse(drow.local_sources_json) || []; } catch (_) { localSources = []; }
    }
  } catch (_) { /* colonne absente sur base ancienne : on ignore */ }

  return jsonResp({ mac: dev.mac, license, presence, sources, localSources });
}

async function handleDevicesCreate(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  if (!body.customer_id || !body.mac) {
    return errResp('missing_fields', 'customer_id and mac required', 400);
  }
  if (!/^MK(?::[0-9A-F]{2}){5}$/i.test(body.mac)) {
    return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
  }
  const id = genId('dev');
  const now = Date.now();
  try {
    await env.DB
      .prepare(
        `INSERT INTO devices (id, customer_id, mac, label,
                              first_seen_at, last_seen_at)
         VALUES (?, ?, ?, ?, ?, ?)`,
      )
      .bind(id, body.customer_id, body.mac, body.label || null, now, now)
      .run();
  } catch (e) {
    return errResp('duplicate_mac', 'This MAC already exists', 409);
  }
  await logAudit(env, request, actor, 'device.create', { type: 'device', id }, null, body);
  return jsonResp({ id }, 201);
}

// Verifie qu'un revendeur a le droit d'agir sur ce device (le sien),
// ou que c'est l'owner. Renvoie le device, ou une reponse d'erreur.
async function deviceForActor(env, id, user) {
  const dev = await env.DB
    .prepare('SELECT id, mac, reseller_id, block_status FROM devices WHERE id = ?')
    .bind(id).first();
  if (!dev) return { error: errResp('not_found', 'Device not found', 404) };
  if (user && user.role === 'reseller' && dev.reseller_id !== user.sub) {
    return { error: errResp('forbidden', 'Cet appareil ne vous appartient pas', 403) };
  }
  return { dev };
}

// PATCH /devices/:id { block_status: 'active'|'frozen'|'banned' }
// Geler (rappel de paiement), bannir (abus), ou reactiver une MAC.
async function handleDeviceUpdate(request, env, id, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const r = await deviceForActor(env, id, user);
  if (r.error) return r.error;
  const allowed = ['active', 'frozen', 'banned'];
  const next = body.block_status === 'active' ? null : body.block_status;
  if (body.block_status !== undefined && !allowed.includes(body.block_status)) {
    return errResp('bad_status', "block_status doit etre 'active', 'frozen' ou 'banned'", 400);
  }
  await env.DB.prepare('UPDATE devices SET block_status = ? WHERE id = ?')
    .bind(next ?? null, id).run();
  await logAudit(env, request, actor, 'device.block',
    { type: 'device', id }, { block_status: r.dev.block_status }, { block_status: next });
  const blockKind = body.block_status === 'frozen'
    ? 'suspend'
    : body.block_status === 'banned'
      ? 'block'
      : 'resume';
  await notifyBox(env, r.dev.mac, blockKind);
  return jsonResp({ updated: 1, block_status: next });
}

// DELETE /devices/:id — supprime la MAC (et ses licences en cascade).
// NB : si l'app reste installee, elle se re-enregistrera au prochain
// heartbeat (nouvel essai). Pour stopper un abuseur, prefere 'banned'.
async function handleDeviceDelete(env, id, actor, user) {
  const r = await deviceForActor(env, id, user);
  if (r.error) return r.error;
  await env.DB.prepare('DELETE FROM devices WHERE id = ?').bind(id).run();
  await logAudit(env, null, actor, 'device.delete',
    { type: 'device', id }, { mac: r.dev.mac }, null);
  await notifyBox(env, r.dev.mac, 'device_delete');
  return jsonResp({ deleted: 1 });
}

// =========================================================
//  LICENSES HANDLERS
// =========================================================
//  Le coeur du systeme. Activer = creer une license.
//  POST /api/v1/licenses
//    { customer_id, device_id, app_id, plan: '1m'|'3m'|'6m'|'1y'|'lifetime',
//      custom_days?: number }
//
//  Le serveur calcule expires_at depuis plan + now :
//    1m → +30 jours, 3m → +90, 6m → +180, 1y → +365, lifetime → null
//    custom_days → +custom_days
// =========================================================

function planToDays(plan, customDays) {
  // Essais courts GRATUITS : 'trial_2h', 'trial_24h', 'trial_48h'…
  // → fraction de jour (les heures fonctionnent dans le calcul
  // d'expiration : days * 24h * 60min… donc 2/24 jour = 2 heures pile).
  const hm = /^trial_(\d+)h$/.exec(plan || '');
  if (hm) return Number(hm[1]) / 24;
  // Essais GRATUITS en JOURS : 'trial_7d', 'trial_3d'… (ex. l'essai
  // standard de 7 jours proposé dans le panel d'activation).
  const dm = /^trial_(\d+)d$/.exec(plan || '');
  if (dm) return Number(dm[1]);
  switch (plan) {
    case '1m':
    case 'monthly': return 30;
    case '3m':
    case 'quarterly': return 90;
    case '6m':
    case 'biannual': return 180;
    case '1y':
    case 'yearly': return 365;
    case 'lifetime': return null;
    case 'custom': {
      const d = Number(customDays);
      if (!(d > 0)) return 30;
      // Plafond 10 ans : un custom_days énorme ne doit pas créer une date absurde.
      return Math.min(Math.round(d), 3650);
    }
    case 'trial': return 7;
    default: return 30;
  }
}

/// null si le plan est connu, sinon un message. Refuse les essais démesurés.
function unknownPlanMessage(plan) {
  if (typeof plan !== 'string' || !plan) return 'plan requis';
  if (plan === 'trial') return null;
  const hm = /^trial_(\d+)h$/.exec(plan);
  if (hm) return Number(hm[1]) > 24 * 30 ? 'durée d essai trop longue' : null;
  const dm = /^trial_(\d+)d$/.exec(plan);
  if (dm) return Number(dm[1]) > 90 ? 'durée d essai trop longue' : null;
  if (plan.startsWith('trial')) return 'plan d essai inconnu';
  const known = ['1m', 'monthly', '3m', 'quarterly', '6m', 'biannual', '1y', 'yearly', 'lifetime', 'custom'];
  if (!known.includes(plan)) return 'plan inconnu';
  return null;
}

async function handleLicensesList(request, env, user) {
  const url = new URL(request.url);
  const status = url.searchParams.get('status');
  const appId = url.searchParams.get('app_id');
  const where = []; const binds = [];
  if (status) { where.push('l.status = ?'); binds.push(status); }
  if (appId)  { where.push('l.app_id = ?'); binds.push(appId); }
  if (user && user.role === 'reseller') {
    where.push('l.reseller_id = ?');
    binds.push(user.sub);
  }
  const whereSql = where.length ? ' WHERE ' + where.join(' AND ') : '';
  const { limit, offset } = parsePageQuery(url);
  const from = `FROM licenses l
             JOIN customers c ON l.customer_id = c.id
             JOIN devices   d ON l.device_id   = d.id
             JOIN apps      a ON l.app_id      = a.id`;
  const page = await pagedQuery(
    env,
    `SELECT COUNT(*) as n ${from}${whereSql}`,
    binds,
    `SELECT l.id, l.customer_id, l.device_id, l.app_id, l.status,
            l.plan, l.started_at, l.expires_at, l.auto_renew, l.reseller_id,
            c.name as customer_name, c.email as customer_email,
            d.mac as device_mac, d.label as device_label,
            a.name as app_name
       ${from}${whereSql}
      ORDER BY l.created_at DESC LIMIT ? OFFSET ?`,
    binds,
    limit,
    offset,
  );
  const now = Date.now();
  // Le statut en base reste souvent « active » après la date. On le
  // recalcule ici, en acceptant les secondes comme les millisecondes.
  page.items = page.items.map((row) => ({
    ...row,
    status: liveLicenseStatus(row.status, row.expires_at, now),
    started_at: epochMs(row.started_at),
    expires_at: epochMs(row.expires_at),
  }));
  return jsonResp(page);
}

async function handleLicensesCreate(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  if (!body.customer_id || !body.device_id || !body.app_id) {
    return errResp('missing_fields',
      'customer_id, device_id and app_id required', 400);
  }
  const id = genId('lic');
  const now = Date.now();
  const days = planToDays(body.plan, body.custom_days);
  const expiresAt = days === null ? null : now + days * 24 * 60 * 60 * 1000;
  try {
    await env.DB
      .prepare(
        `INSERT INTO licenses
          (id, customer_id, device_id, app_id, status, plan,
           started_at, expires_at, auto_renew, reseller_id, notes,
           created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      )
      .bind(
        id,
        body.customer_id,
        body.device_id,
        body.app_id,
        'active',
        body.plan || '1m',
        now,
        expiresAt,
        body.auto_renew ? 1 : 0,
        body.reseller_id || null,
        body.notes || null,
        now,
        now,
      )
      .run();
  } catch (e) {
    return errResp('duplicate_license',
      'This device already has a license for this app', 409);
  }
  await logAudit(env, request, actor, 'license.create',
    { type: 'license', id }, null, { ...body, expires_at: expiresAt });
  return jsonResp({ id, expires_at: expiresAt }, 201);
}

async function handleLicensesUpdate(request, env, id, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const before = await env.DB.prepare('SELECT * FROM licenses WHERE id = ?').bind(id).first();
  if (!before) return errResp('not_found', 'License not found', 404);
  const fields = ['status', 'plan', 'expires_at', 'auto_renew', 'notes'];
  const sets = []; const vals = [];
  for (const f of fields) {
    if (body[f] !== undefined) {
      sets.push(`${f} = ?`);
      vals.push(f === 'auto_renew' ? (body[f] ? 1 : 0) : body[f]);
    }
  }
  if (sets.length === 0) return jsonResp({ updated: 0 });
  sets.push('updated_at = ?'); vals.push(Date.now());
  vals.push(id);
  await env.DB.prepare(`UPDATE licenses SET ${sets.join(', ')} WHERE id = ?`).bind(...vals).run();
  await logAudit(env, request, actor, 'license.update', { type: 'license', id }, before, body);
  return jsonResp({ updated: 1 });
}

async function handleLicensesRenew(request, env, id, actor) {
  let body = {};
  try { body = await request.json(); } catch (_) {}
  const before = await env.DB.prepare('SELECT * FROM licenses WHERE id = ?').bind(id).first();
  if (!before) return errResp('not_found', 'License not found', 404);
  if (body.plan) {
    const planError = unknownPlanMessage(body.plan);
    if (planError) return errResp('bad_plan', planError, 400);
  }
  const days = planToDays(body.plan || before.plan || '1y', body.custom_days);
  // Déjà à vie : on ne raccourcit jamais, on ne réécrit pas la date.
  if (before.expires_at == null) {
    if (days !== null) {
      return errResp('already_lifetime', 'Licence à vie : un renouvellement daté est refusé.', 409);
    }
    return jsonResp({ updated: 0, expires_at: null, already_lifetime: true });
  }
  const now = Date.now();
  // On etend a partir de la date la plus tardive entre maintenant et l'expiry
  // actuel, pour qu'un renouvellement avant expiration cumule les jours
  // (au lieu de remettre a now+1y et perdre les jours restants).
  const base = before.expires_at && before.expires_at > now ? before.expires_at : now;
  const newExpiry = days === null ? null : base + days * 24 * 60 * 60 * 1000;
  await env.DB
    .prepare(
      `UPDATE licenses
       SET status = 'active', plan = ?, expires_at = ?, updated_at = ?
       WHERE id = ?`,
    )
    .bind(body.plan || before.plan, newExpiry, now, id)
    .run();
  await logAudit(env, request, actor, 'license.renew',
    { type: 'license', id }, before, { plan: body.plan, expires_at: newExpiry });
  return jsonResp({ updated: 1, expires_at: newExpiry });
}

// =========================================================
//  RESELLERS · CREDITS · ACTIVATION (panel revendeurs)
// =========================================================

/// `true` si l'acteur est proprietaire de la plateforme (toi/admins),
/// par opposition a un revendeur cloisonne.
function isOwner(user) {
  return user && (user.role === 'super_admin' || user.role === 'admin');
}

// ----- Login revendeur (table `resellers`, role JWT 'reseller') -----
// =========================================================
//  REVENDEURS — droits À LA CARTE (cases à cocher) + inscription
// =========================================================
//  L'admin coche EXACTEMENT les droits qu'il accorde à chaque revendeur
//  (pas de niveaux figés). Liste canonique des droits attribuables :
const RESELLER_CAPS_ALL = [
  'activate',    // activer un appareil
  'sources',     // pousser une source (playlist) aux clients
  'resellers',   // gérer ses propres sous-revendeurs
  'devices',     // voir ses appareils
  'activations', // voir ses activations
];

//  Ancien modèle « niveaux » — gardé UNIQUEMENT pour dériver les droits
//  des comptes créés avant les cases à cocher (rétro-compat).
const RESELLER_LEGACY_LEVEL = {
  basique: ['activate'],
  standard: ['activate', 'sources'],
  confiance: ['activate', 'sources', 'resellers', 'devices', 'activations'],
};

/// Normalise les droits d'un revendeur en tableau. Priorité au champ
/// `permissions` (JSON). Sinon on dérive de l'ancien `level`. Sinon, le
/// minimum vital : activer des appareils.
function resellerPerms(permissionsVal, level) {
  if (Array.isArray(permissionsVal)) return permissionsVal;
  if (typeof permissionsVal === 'string' && permissionsVal) {
    try { const a = JSON.parse(permissionsVal); if (Array.isArray(a)) return a; } catch (_) {}
  }
  return RESELLER_LEGACY_LEVEL[level] || ['activate'];
}

/// Ne garde que les droits connus (anti-injection) avant stockage.
function sanitizePerms(arr) {
  if (!Array.isArray(arr)) return [];
  return RESELLER_CAPS_ALL.filter((c) => arr.includes(c));
}

/// true si l'acteur a le droit `cap`. L'admin (super_admin) a TOUT ;
/// un revendeur n'a que ce que l'admin lui a coché.
function resellerCan(user, cap) {
  if (!user || user.role !== 'reseller') return true;
  return resellerPerms(user.permissions, user.level).includes(cap);
}

/// Ajoute les colonnes `level` (legacy) et `permissions` si absentes.
async function ensureResellerLevel(env) {
  try {
    await env.DB
      .prepare("ALTER TABLE resellers ADD COLUMN level TEXT NOT NULL DEFAULT 'basique'")
      .run();
  } catch (_) { /* colonne déjà présente */ }
  try {
    await env.DB.prepare('ALTER TABLE resellers ADD COLUMN permissions TEXT').run();
  } catch (_) { /* colonne déjà présente */ }
}

// ----- Auto-inscription revendeur (PUBLIC, via le lien unique) -----
//  Le revendeur ouvre le lien, choisit identifiant + mot de passe. Le
//  compte est créé en statut 'pending' (0 crédit, droit 'activate' par
//  défaut) : il n'a AUCUN accès tant que l'admin ne l'a pas activé et ne
//  lui a pas coché ses droits + donné des crédits. L'admin garde la main.
async function handleResellerSignup(request, env) {
  // Anti-spam : 5 inscriptions / heure par IP (le lien est public).
  if (!await rateLimitHit(env, request, 'signup', 5, 60 * 60 * 1000)) {
    return errResp('rate_limited', 'Trop d\'inscriptions. Réessaie plus tard.', 429);
  }
  await ensureResellerLevel(env);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const email = (body.email || '').trim().toLowerCase();
  const password = body.password || '';
  const name = (body.name || '').trim() || null;
  if (!email || !password) {
    return errResp('missing_fields', 'Identifiant et mot de passe requis', 400);
  }
  if (email.length < 3) return errResp('bad_email', 'Identifiant trop court', 400);
  if (!strongPassword(password)) {
    return errResp('weak_password', '12 caractères, majuscule, minuscule et chiffre requis.', 400);
  }
  const existing = await env.DB
    .prepare('SELECT id FROM resellers WHERE email = ?').bind(email).first();
  if (existing) return errResp('email_taken', 'Cet identifiant est déjà pris', 409);
  const id = genId('rsl');
  const now = Date.now();
  const hash = await hashPassword(password);
  // `ON CONFLICT(email) DO NOTHING` : deux inscriptions simultanées du même
  // identifiant passaient toutes deux la lecture ci-dessus ; la seconde
  // heurtait UNIQUE(email) et finissait en 500 au lieu de 409.
  const res = await env.DB
    .prepare(
      `INSERT INTO resellers
        (id, email, password_hash, name, credit_balance_cents, credit_balance,
         commission_rate, status, level, permissions, created_at)
       VALUES (?, ?, ?, ?, 0, 0, 0.20, 'pending', 'basique', ?, ?)
       ON CONFLICT(email) DO NOTHING`,
    )
    .bind(id, email, hash, name, JSON.stringify(['activate']), now)
    .run();
  if (!res || !res.meta || res.meta.changes !== 1) {
    return errResp('email_taken', 'Cet identifiant est déjà pris', 409);
  }
  return jsonResp({ ok: true, pending: true }, 201);
}

async function handleResellerLogin(request, env) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const email = (body.email || '').trim().toLowerCase();
  const password = body.password || '';
  if (!email || !password) {
    return errResp('missing_fields', 'email and password required', 400);
  }
  // Anti-brute-force : 10 tentatives / 10 min par IP. Succès = reset.
  const loginBucket = 'rlogin:' + (await digest(email)).slice(0, 32);
  if (!await rateLimitHit(env, request, 'rlogin', 30, 10 * 60 * 1000) || !await rateLimitHit(env, request, loginBucket, 5, 10 * 60 * 1000)) {
    return errResp('rate_limited',
      'Trop de tentatives de connexion. Réessaie dans ~10 minutes.', 429);
  }
  const secret = authSecret(env);
  if (!secret) {
    return errResp('auth_unconfigured', 'Authentification indisponible.', 503);
  }
  await ensureResellerLevel(env);
  const row = await env.DB
    .prepare('SELECT id, email, password_hash, name, status, level, permissions, credit_balance FROM resellers WHERE email = ?')
    .bind(email)
    .first();
  if (!row) {
    await verifyPassword(password, DUMMY_PASSWORD_HASH);
    return errResp('bad_credentials', 'Invalid credentials', 401);
  }
  // Vérifie d'abord le mot de passe (évite de révéler le statut d'un
  // compte sur une mauvaise saisie), puis distingue pending/suspended.
  const ok = await verifyPassword(password, row.password_hash);
  if (!ok) return errResp('bad_credentials', 'Invalid credentials', 401);
  if (row.status === 'pending') {
    return errResp('pending', 'Compte en attente de validation par l\'administrateur.', 403);
  }
  if (row.status !== 'active') {
    return errResp('suspended', 'Compte suspendu. Contacte l\'administrateur.', 403);
  }
  const level = row.level || 'basique';
  const permissions = resellerPerms(row.permissions, level);
  const loginUser = { sub: row.id, email: row.email, role: 'reseller', name: row.name, level, permissions };
  if (!await verifyFactor(env, loginUser, body.code, body.recovery === true)) return errResp('two_factor_required', 'Code Google Authenticator ou code de secours requis.', 401);
  await rateLimitReset(env, request, loginBucket);
  const session = await createSession(env, loginUser);
  await logAudit(env, request, {type: loginUser.role === 'reseller' ? 'reseller' : 'admin', id: loginUser.sub}, 'session.login', {type:'session',id:session.sid}, null, null);
  const token = await signJwt(
    { ...loginUser, sid: session.sid },
    secret,
  );
  return withResponseHeader(jsonResp({
    token,
    user: {
      id: row.id, email: row.email, name: row.name,
      role: 'reseller', level, permissions, credit_balance: row.credit_balance,
    },
  }), 'Set-Cookie', sessionCookie(session.refresh));
}

// ----- /me : profil de l'acteur courant (+ solde si revendeur) -----
async function handleMe(env, user) {
  if (user.role === 'reseller') {
    await ensureResellerLevel(env);
    const r = await env.DB
      .prepare('SELECT id, email, name, status, level, permissions, credit_balance, commission_rate FROM resellers WHERE id = ?')
      .bind(user.sub)
      .first();
    if (!r) return errResp('not_found', 'Reseller not found', 404);
    return jsonResp({ user: {
      ...r,
      level: r.level || 'basique',
      permissions: resellerPerms(r.permissions, r.level),
      role: 'reseller',
    } });
  }
  return jsonResp({ user });
}

// ----- Changer SON PROPRE mot de passe (admin OU revendeur) -----
async function handleChangeOwnPassword(request, env, user, actor) {
  if (!await rateLimitHit(env, request, 'password:' + user.sub, 10, 600000)) return errResp('rate_limited', 'Trop de tentatives.', 429);
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const current = body.current_password || '';
  const next = body.new_password || '';
  // Accès privilégiés : minimum 12 avec classes de caractères.
  // (4 était trop faible pour des identifiants à fort privilège.)
  if (!strongPassword(next)) {
    return errResp('weak_password', 'Le nouveau mot de passe doit faire 12 caractères, une majuscule, une minuscule et un chiffre', 400);
  }
  const table = user.role === 'reseller' ? 'resellers' : 'admin_users';
  const row = await env.DB
    .prepare(`SELECT password_hash FROM ${table} WHERE id = ?`)
    .bind(user.sub).first();
  if (!row) return errResp('not_found', 'Compte introuvable', 404);
  const ok = await verifyPassword(current, row.password_hash);
  if (!ok) return errResp('bad_current', 'Mot de passe actuel incorrect', 401);
  const hash = await hashPassword(next);
  const changed = Date.now();
  await ensurePasswordChangedColumn(env, table);
  await env.DB.prepare(
    `UPDATE ${table} SET password_hash = ?, password_changed_at = ? WHERE id = ?`,
  ).bind(hash, changed, user.sub).run();
  await revokeSessions(env, user, user.sid);
  await logAudit(env, request, actor, 'password.change_self',
    { type: user.role === 'reseller' ? 'reseller' : 'admin', id: user.sub }, null, null);
  return jsonResp({ ok: true });
}

// ----- plan_costs : cout en credits par plan -----
async function handlePlanCostsList(env) {
  const rs = await env.DB
    .prepare('SELECT plan, credits FROM plan_costs ORDER BY credits ASC')
    .all();
  return jsonResp({ items: rs.results || [] });
}

async function handlePlanCostsUpdate(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const costs = body.costs || body;  // { monthly: 1, yearly: 10, ... }
  const entries = Object.entries(costs)
    .filter(([, v]) => Number.isFinite(Number(v)));
  if (entries.length === 0) {
    return errResp('missing_fields', 'costs map required', 400);
  }
  const stmts = entries.map(([plan, credits]) =>
    env.DB.prepare(
      `INSERT INTO plan_costs (plan, credits) VALUES (?, ?)
       ON CONFLICT(plan) DO UPDATE SET credits = excluded.credits`,
    ).bind(plan, Math.max(0, Math.round(Number(credits)))),
  );
  await env.DB.batch(stmts);
  await logAudit(env, request, actor, 'plan_costs.update',
    { type: 'plan_costs', id: 'all' }, null, costs);
  return jsonResp({ updated: entries.length });
}

/// Cout en credits d'un plan (table plan_costs, avec defauts de secours).
async function planCreditCost(env, plan) {
  // Tout essai ('trial', 'trial_2h', 'trial_24h'…) est GRATUIT : 0 crédit.
  // On peut donc activer un test même avec 0 crédit / sans paiement.
  if (typeof plan === 'string' && plan.startsWith('trial')) return 0;
  const row = await env.DB
    .prepare('SELECT credits FROM plan_costs WHERE plan = ?')
    .bind(plan)
    .first();
  if (row) return row.credits;
  // Défauts de secours (si la table plan_costs n'a pas la ligne) :
  // 1 crédit = 1 an, 2 crédits = à vie (cf. migration 009).
  const def = { trial: 0, monthly: 1, quarterly: 3, biannual: 5, yearly: 1, lifetime: 2, custom: 1 };
  return def[plan] != null ? def[plan] : 1;
}

// ----- Resellers CRUD (owner) -----
async function handleResellersList(env, user) {
  await ensureResellerLevel(env);
  // Owner : tout l'arbre. Revendeur : seulement SES sous-revendeurs directs.
  const reseller = user && user.role === 'reseller';
  const where = reseller ? 'WHERE r.parent_reseller_id = ?' : '';
  const binds = reseller ? [user.sub] : [];
  const rs = await env.DB
    .prepare(
      `SELECT r.id, r.email, r.name, r.status, r.level, r.permissions, r.credit_balance,
              r.commission_rate, r.parent_reseller_id, r.created_at,
              (SELECT COUNT(*) FROM devices d   WHERE d.reseller_id = r.id) as devices,
              (SELECT COUNT(*) FROM licenses l  WHERE l.reseller_id = r.id) as licenses,
              (SELECT COUNT(*) FROM resellers s WHERE s.parent_reseller_id = r.id) as sub_resellers
       FROM resellers r ${where} ORDER BY r.created_at DESC LIMIT 500`,
    )
    .bind(...binds)
    .all();
  // On renvoie `permissions` en tableau prêt à cocher côté panel.
  const items = (rs.results || []).map((r) => ({
    ...r,
    permissions: resellerPerms(r.permissions, r.level),
  }));
  return jsonResp({ items });
}

async function handleResellersGet(env, id, user) {
  const row = await env.DB
    .prepare('SELECT id, email, name, status, credit_balance, commission_rate, parent_reseller_id, created_at FROM resellers WHERE id = ?')
    .bind(id)
    .first();
  if (!row) return errResp('not_found', 'Reseller not found', 404);
  // Un revendeur ne voit que lui-meme ou ses enfants directs.
  if (user && user.role === 'reseller'
      && id !== user.sub && row.parent_reseller_id !== user.sub) {
    return errResp('forbidden', 'Forbidden', 403);
  }
  return jsonResp(row);
}

async function handleResellersCreate(request, env, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const email = (body.email || '').trim().toLowerCase();
  const password = body.password || '';
  if (!email || !password) {
    return errResp('missing_fields', 'email and password required', 400);
  }
  if (!strongPassword(password)) return errResp('weak_password', '12 caractères, majuscule, minuscule et chiffre requis.', 400);
  if (body.status && !['active','suspended'].includes(body.status)) return errResp('bad_status', 'Statut invalide.', 400);
  const isReseller = user && user.role === 'reseller';
  const parentId = isReseller ? user.sub : null;
  const initial = Math.max(0, parseInt(body.credit_balance || 0, 10) || 0);
  const commission = Number.isFinite(Number(body.commission_rate))
    ? Number(body.commission_rate) : 0.20;

  // Si c'est un revendeur qui cree un sous-revendeur, les credits
  // initiaux sont TRANSFERES depuis son propre solde (pas crees).
  let parentBalanceAfter = null;
  if (isReseller && initial > 0) {
    const parent = await env.DB
      .prepare('SELECT credit_balance FROM resellers WHERE id = ?')
      .bind(user.sub).first();
    if (!parent) return errResp('not_found', 'Parent reseller not found', 404);
    if (parent.credit_balance < initial) {
      return errResp('insufficient_credits',
        `Credits insuffisants (besoin ${initial}, solde ${parent.credit_balance})`, 402);
    }
    parentBalanceAfter = parent.credit_balance - initial;
  }

  const id = genId('rsl');
  const now = Date.now();
  const hash = await hashPassword(password);
  try {
    await env.DB
      .prepare(
        `INSERT INTO resellers
          (id, email, password_hash, name, credit_balance_cents,
           credit_balance, commission_rate, status, parent_reseller_id, created_at)
         VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?)`,
      )
      .bind(id, email, hash, body.name || null, initial, commission, body.status || 'active', parentId, now)
      .run();
  } catch (e) {
    return errResp('duplicate_email', 'A reseller with this email already exists', 409);
  }

  // Ecritures de credits (atomiques).
  const stmts = [];
  if (initial > 0) {
    stmts.push(env.DB.prepare(
      `INSERT INTO credit_ledger
        (id, reseller_id, delta, reason, balance_after, actor_type, actor_id, note, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(genId('cl'), id, initial, parentId ? 'transfer_in' : 'issue',
           initial, actor.type, actor.id, 'Credits initiaux', now));
  }
  if (isReseller && initial > 0) {
    stmts.push(env.DB.prepare('UPDATE resellers SET credit_balance = ? WHERE id = ?')
      .bind(parentBalanceAfter, user.sub));
    stmts.push(env.DB.prepare(
      `INSERT INTO credit_ledger
        (id, reseller_id, delta, reason, balance_after, actor_type, actor_id, note, created_at)
       VALUES (?, ?, ?, 'transfer_out', ?, ?, ?, ?, ?)`,
    ).bind(genId('cl'), user.sub, -initial, parentBalanceAfter, actor.type, actor.id,
           'Vers ' + email, now));
  }
  if (stmts.length) await env.DB.batch(stmts);

  await logAudit(env, request, actor, 'reseller.create',
    { type: 'reseller', id }, null, { email, name: body.name, initial, parent: parentId });
  return jsonResp({ id, credit_balance: initial }, 201);
}

async function handleResellersUpdate(request, env, id, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const before = await env.DB.prepare('SELECT * FROM resellers WHERE id = ?').bind(id).first();
  if (!before) return errResp('not_found', 'Reseller not found', 404);
  // Un revendeur ne peut modifier que ses propres enfants directs.
  if (user && user.role === 'reseller' && before.parent_reseller_id !== user.sub) {
    return errResp('forbidden', 'Forbidden', 403);
  }
  await ensureResellerLevel(env);
  const sets = []; const vals = [];
  if (body.name !== undefined) { sets.push('name = ?'); vals.push(body.name); }
  if (body.status !== undefined) { sets.push('status = ?'); vals.push(body.status); }
  // DROITS À LA CARTE (cases cochées par l'admin) — owner uniquement.
  // On ne garde que les droits connus puis on stocke en JSON.
  if (body.permissions !== undefined && isOwner(user)) {
    sets.push('permissions = ?');
    vals.push(JSON.stringify(sanitizePerms(body.permissions)));
  }
  // Seul l'owner peut changer la commission.
  if (body.commission_rate !== undefined && isOwner(user)) {
    sets.push('commission_rate = ?'); vals.push(Number(body.commission_rate));
  }
  if (body.status !== undefined && !['active','suspended','pending'].includes(body.status)) return errResp('bad_status', 'Statut invalide.', 400);
  if (body.password) {
    if (!strongPassword(body.password)) return errResp('weak_password', '12 caractères, majuscule, minuscule et chiffre requis.', 400);
    await ensurePasswordChangedColumn(env, 'resellers');
    sets.push('password_hash = ?', 'password_changed_at = ?'); vals.push(await hashPassword(body.password), Date.now());
    await revokeSessions(env, { sub: id, role: 'reseller' });
  }
  if (sets.length === 0) return jsonResp({ updated: 0 });
  vals.push(id);
  await env.DB.prepare(`UPDATE resellers SET ${sets.join(', ')} WHERE id = ?`).bind(...vals).run();
  if (body.status && body.status !== 'active') await revokeSessions(env, {sub:id,role:'reseller'});
  await logAudit(env, request, actor, 'reseller.update', { type: 'reseller', id }, redactSecrets(before), redactSecrets(body));
  return jsonResp({ updated: 1 });
}

// ----- Credits : owner emet (mint) ; revendeur TRANSFERE a ses enfants -----
async function handleResellerCreditsIssue(request, env, id, actor, user) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const amount = parseInt(body.amount, 10);
  if (!Number.isFinite(amount) || amount === 0) {
    return errResp('bad_amount', 'amount required (positif = ajouter, negatif = retirer)', 400);
  }
  const target = await env.DB
    .prepare('SELECT credit_balance, parent_reseller_id FROM resellers WHERE id = ?')
    .bind(id).first();
  if (!target) return errResp('not_found', 'Reseller not found', 404);
  const now = Date.now();

  // --- OWNER : frappe / retire des credits (creation depuis rien) ---
  if (isOwner(user)) {
    const newBalance = target.credit_balance + amount;
    if (newBalance < 0) {
      return errResp('insufficient_credits', 'Le solde resultant serait negatif', 400);
    }
    await env.DB.batch([
      env.DB.prepare('UPDATE resellers SET credit_balance = ? WHERE id = ?').bind(newBalance, id),
      env.DB.prepare(
        `INSERT INTO credit_ledger
          (id, reseller_id, delta, reason, balance_after, actor_type, actor_id, note, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(genId('cl'), id, amount, amount > 0 ? 'issue' : 'adjust', newBalance,
             actor.type, actor.id, body.note || null, now),
    ]);
    await logAudit(env, request, actor, 'reseller.credits',
      { type: 'reseller', id }, { balance: target.credit_balance }, { amount, balance: newBalance });
    return jsonResp({ credit_balance: newBalance, delta: amount });
  }

  // --- REVENDEUR : transfert depuis SON solde vers un de SES enfants ---
  if (target.parent_reseller_id !== user.sub) {
    return errResp('forbidden', 'Ce revendeur n\'est pas votre sous-revendeur', 403);
  }
  const parent = await env.DB
    .prepare('SELECT credit_balance FROM resellers WHERE id = ?').bind(user.sub).first();
  let parentAfter; let childAfter;
  if (amount > 0) {
    // Donner au sous-revendeur.
    if (parent.credit_balance < amount) {
      return errResp('insufficient_credits',
        `Credits insuffisants (besoin ${amount}, solde ${parent.credit_balance})`, 402);
    }
    parentAfter = parent.credit_balance - amount;
    childAfter = target.credit_balance + amount;
  } else {
    // Reprendre au sous-revendeur (amount negatif).
    const take = -amount;
    if (target.credit_balance < take) {
      return errResp('insufficient_credits',
        'Le sous-revendeur n\'a pas assez de credits a reprendre', 400);
    }
    childAfter = target.credit_balance + amount; // amount < 0
    parentAfter = parent.credit_balance + take;
  }
  await env.DB.batch([
    env.DB.prepare('UPDATE resellers SET credit_balance = ? WHERE id = ?').bind(childAfter, id),
    env.DB.prepare('UPDATE resellers SET credit_balance = ? WHERE id = ?').bind(parentAfter, user.sub),
    env.DB.prepare(
      `INSERT INTO credit_ledger
        (id, reseller_id, delta, reason, balance_after, actor_type, actor_id, note, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(genId('cl'), id, amount, amount > 0 ? 'transfer_in' : 'transfer_out',
           childAfter, actor.type, actor.id, body.note || null, now),
    env.DB.prepare(
      `INSERT INTO credit_ledger
        (id, reseller_id, delta, reason, balance_after, actor_type, actor_id, note, created_at)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`,
    ).bind(genId('cl'), user.sub, -amount, amount > 0 ? 'transfer_out' : 'transfer_in',
           parentAfter, actor.type, actor.id, body.note || null, now),
  ]);
  await logAudit(env, request, actor, 'reseller.credits.transfer',
    { type: 'reseller', id }, { balance: target.credit_balance }, { amount, balance: childAfter });
  return jsonResp({ credit_balance: childAfter, delta: amount, your_balance: parentAfter });
}

async function handleResellerCreditsList(env, id, user) {
  // Owner : n'importe lequel. Revendeur : soi-meme ou un enfant direct.
  if (user && user.role === 'reseller' && id !== user.sub) {
    const t = await env.DB
      .prepare('SELECT parent_reseller_id FROM resellers WHERE id = ?').bind(id).first();
    if (!t || t.parent_reseller_id !== user.sub) {
      return errResp('forbidden', 'Forbidden', 403);
    }
  }
  const rs = await env.DB
    .prepare(
      `SELECT id, delta, reason, balance_after, ref_device_mac, ref_license_id, note, created_at
       FROM credit_ledger WHERE reseller_id = ? ORDER BY created_at DESC LIMIT 300`,
    )
    .bind(id)
    .all();
  return jsonResp({ items: rs.results || [] });
}

// ----- TRANSFERT d'abonnement (ancienne MAC → nouvelle MAC) -----
//  RIGUEUR BUSINESS : un client qui a PAYÉ ne doit JAMAIS perdre son
//  accès parce que l'identifiant de son appareil a changé (nouveau
//  téléphone, réinstallation, mise à jour qui a changé l'ANDROID_ID…).
//  Ici on DÉPLACE la licence + la source de l'ancienne MAC vers la
//  nouvelle, en gardant EXACTEMENT le temps restant. GRATUIT (aucun
//  crédit débité) : changer d'appareil ne se paie pas.
async function handleDeviceTransfer(request, env, user, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const oldMac = (body.old_mac || '').trim().toUpperCase();
  const newMac = (body.new_mac || '').trim().toUpperCase();
  const macRx = /^MK(?::[0-9A-F]{2}){5}$/i;
  if (!macRx.test(oldMac)) return errResp('bad_mac', 'Ancienne MAC invalide.', 400);
  if (!macRx.test(newMac)) return errResp('bad_mac', 'Nouvelle MAC invalide.', 400);
  if (oldMac === newMac) return errResp('same_mac', 'Les deux MAC sont identiques.', 400);

  const isReseller = user.role === 'reseller';
  const now = Date.now();

  const oldDev = await env.DB
    .prepare('SELECT id, customer_id, reseller_id FROM devices WHERE mac = ?')
    .bind(oldMac).first();
  if (!oldDev) return errResp('not_found', 'Ancienne MAC introuvable.', 404);
  if (isReseller && oldDev.reseller_id && oldDev.reseller_id !== user.sub) {
    return errResp('forbidden', 'Cet appareil ne t\'appartient pas.', 403);
  }

  // Combien de licences à déplacer (pour le retour). 0 = on déplace au
  // moins la source (utile si le client a juste réinstallé).
  const lics = await env.DB
    .prepare('SELECT id, expires_at, status FROM licenses WHERE device_id = ?')
    .bind(oldDev.id).all();
  const licRows = lics.results || [];

  // Nouveau device : on réutilise le MÊME client (identité préservée).
  let newDev = await env.DB
    .prepare('SELECT id, reseller_id FROM devices WHERE mac = ?')
    .bind(newMac).first();
  let newDeviceId;
  if (newDev) {
    if (isReseller && newDev.reseller_id && newDev.reseller_id !== user.sub) {
      return errResp('forbidden', 'La nouvelle MAC appartient à un autre revendeur.', 403);
    }
    newDeviceId = newDev.id;
    await env.DB.prepare(
      'UPDATE devices SET customer_id = ?, reseller_id = COALESCE(reseller_id, ?), block_status = NULL, last_seen_at = ? WHERE id = ?',
    ).bind(oldDev.customer_id, oldDev.reseller_id, now, newDeviceId).run();
  } else {
    newDeviceId = genId('dev');
    await env.DB.prepare(
      `INSERT INTO devices (id, customer_id, mac, label, reseller_id, first_seen_at, last_seen_at)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
    ).bind(newDeviceId, oldDev.customer_id, newMac,
           body.label || 'Transfert', oldDev.reseller_id, now, now).run();
  }

  // Déplace les licences vers le nouveau device (temps restant intact).
  await env.DB.prepare(
    'UPDATE licenses SET device_id = ?, customer_id = ?, updated_at = ? WHERE device_id = ?',
  ).bind(newDeviceId, oldDev.customer_id, now, oldDev.id).run();

  // Déplace la source IPTV : si la nouvelle MAC en avait déjà une, on la
  // remplace par celle de l'ancienne (le client garde SES identifiants).
  try {
    await ensureSourcesTable(env);
    await ensureSourcesVersion(env);
    // Une seule transaction : jamais la nouvelle MAC vidée sans que les
    // listes de l'ancienne y soient déplacées (version incrémentée : une
    // écriture concurrente sur ces listes relira l'état réel).
    const [, moved] = await env.DB.batch([
      env.DB.prepare('DELETE FROM device_sources WHERE mac = ?').bind(newMac),
      env.DB.prepare(
        'UPDATE device_sources SET mac = ?, updated_at = ?, version = COALESCE(version, 0) + 1 WHERE mac = ?',
      ).bind(newMac, now, oldMac),
    ]);
    await markSourcesCleared(env, oldMac, now);
    if (moved && moved.meta && moved.meta.changes) {
      await clearSourceTombstone(env, newMac);
    } else {
      await markSourcesCleared(env, newMac, now);
    }
  } catch (_) { /* pas de source à déplacer */ }

  // L'ancien appareil n'a plus de licence → il redevient inactif tout seul.
  await logAudit(env, request, actor, 'device.transfer',
    { type: 'device', id: oldDev.id },
    { old_mac: oldMac }, { new_mac: newMac, moved_licenses: licRows.length });

  return jsonResp({
    ok: true,
    old_mac: oldMac,
    new_mac: newMac,
    moved_licenses: licRows.length,
  });
}

// ----- Ajouter des jours d'essai à UNE MAC déjà connue -----
//  POST /api/v1/trial-extend { mac, days }
//  Secret admin (X-Admin-Secret) ou JWT super_admin.
//  Fin = max(fin d'essai actuelle, maintenant) + N jours.
//  Refuse une MAC invalide, inconnue, ou un nombre de jours
//  qui n'est pas un entier de 1 à 365. N'efface aucune donnée.
async function trialDeadlineForDevice(env, dev, now) {
  let trialStart = dev.first_seen_at || now;
  let trialDays = await configuredTrialDays(env);
  if (trialEnforcementOn(env)) {
    trialStart = await rememberTrialStart(
      env, dev.mac, dev.android_id || '', trialStart,
    );
    trialDays = TRIAL_DAYS;
  }
  const win = trialWindow(trialStart, now, trialDays);
  const ext = await readExtendedUntil(env, dev.mac);
  return ext > win.trialUntil ? ext : win.trialUntil;
}

async function handleTrialExtend(request, env, actor) {
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const mac = String(body.mac || '').trim().toUpperCase();
  if (!/^MK(?::[0-9A-F]{2}){5}$/.test(mac)) {
    return errResp('bad_mac', 'MAC invalide. Format attendu : MK:XX:XX:XX:XX:XX', 400);
  }
  const parsed = parseExtendDays(body.days);
  if (parsed.error) return errResp('bad_days', parsed.error, 400);

  let dev = null;
  try {
    dev = await env.DB.prepare(
      'SELECT id, mac, first_seen_at, android_id, block_status FROM devices WHERE mac = ?',
    ).bind(mac).first();
  } catch (_) {
    try {
      dev = await env.DB.prepare(
        'SELECT id, mac, first_seen_at, block_status FROM devices WHERE mac = ?',
      ).bind(mac).first();
    } catch (_) { dev = null; }
  }
  if (!dev) {
    return errResp(
      'unknown_mac',
      'MAC inconnue. L’appareil doit déjà s’être connecté.',
      404,
    );
  }
  dev.mac = mac;

  const now = Date.now();
  const previous = await trialDeadlineForDevice(env, dev, now);
  const trialUntil = nextTrialEnd(previous, now, parsed.days);

  await ensureTrialAnchorTable(env);
  const existing = await env.DB
    .prepare('SELECT mac FROM trial_anchors WHERE mac = ?')
    .bind(mac).first();
  if (existing) {
    await env.DB.prepare(
      'UPDATE trial_anchors SET extended_until = ? WHERE mac = ?',
    ).bind(trialUntil, mac).run();
  } else {
    await env.DB.prepare(
      'INSERT INTO trial_anchors (mac, android_id, started_at, extended_until) VALUES (?, ?, ?, ?)',
    ).bind(mac, dev.android_id || null, dev.first_seen_at || now, trialUntil).run();
  }
  await env.DB.prepare(
    `INSERT INTO trial_extensions
      (id, mac, days, previous_until, new_until, actor_type, actor_id, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
  ).bind(
    genId('tx'), mac, parsed.days, previous || null, trialUntil,
    actor && actor.type, actor && actor.id, now,
  ).run();
  await logAudit(env, request, actor, 'trial.extend',
    { type: 'device', id: dev.id }, null,
    { mac, days: parsed.days, previous_until: previous, trial_until: trialUntil });
  await notifyBox(env, mac, 'license');

  return jsonResp({
    ok: true,
    mac,
    days: parsed.days,
    previous_until: previous,
    trial_until: trialUntil,
  });
}

// ----- ACTIVATION par MAC (owner ou revendeur autonome) -----
//  Trouve-ou-cree le client + le device (cle = MAC), cree OU renouvelle
//  la licence pour l'app, et DEBITE les credits du revendeur selon le
//  cout du plan. C'est l'endpoint que le portail revendeur appelle.
async function handleActivate(request, env, user, actor, idemSlot = null) {
  // Mesure réelle de la latence serveur (écrite dans l'audit, `took_ms`) et
  // identifiant de corrélation de bout en bout (`X-Request-Id`).
  const t0 = Date.now();
  const correlationId = request.headers.get('X-Request-Id') || null;
  let body;
  try { body = await request.json(); } catch (_) {
    return errResp('bad_json', 'Invalid JSON body', 400);
  }
  const mac = (body.mac || '').trim().toUpperCase();
  const plan = body.plan || 'monthly';
  const appId = body.app_id || 'app_7motion';
  if (!/^MK(?::[0-9A-F]{2}){5}$/i.test(mac)) {
    return errResp('bad_mac', 'mac must be MK:XX:XX:XX:XX:XX', 400);
  }

  // Activation = licence seulement. Le lien M3U est un second appel
  // (PUT /api/v1/sources/:mac). On refuse AVANT toute écriture, sinon
  // une source invalide laissait une licence créée sans débit.
  if (body.source || body.sources) {
    return errResp(
      'source_separate',
      'Activation et lien M3U sont deux opérations distinctes. Posez le lien avec PUT /api/v1/sources/:mac.',
      400,
    );
  }
  const planError = unknownPlanMessage(plan);
  if (planError) return errResp('bad_plan', planError, 400);

  const isReseller = user.role === 'reseller';

  // Les plans et durées sont accordés par le propriétaire, vérifiés ici
  // puis à nouveau par les contraintes SQL (tous les chemins d’écriture).
  // Revendeur a debiter : lui-meme s'il est revendeur ; sinon, si l'owner
  // precise un reseller_id, on debite ce revendeur (vente pour son compte).
  const chargeResellerId = isReseller ? user.sub : (body.reseller_id || null);
  if (chargeResellerId) {
    const policy = await getPolicy(env, chargeResellerId);
    if (policy.expires_at !== null && policy.expires_at <= Date.now()) return errResp('reseller_limit', 'Compte revendeur expiré.', 403);
    if (!policy.allowed_plans.includes(plan)) return errResp('plan_forbidden', 'Ce plan n’est pas autorisé pour ce revendeur.', 403);
    if (policy.max_activations === 0) return errResp('reseller_limit', 'Limite d’activations atteinte.', 403);
  }
  const cost = await planCreditCost(env, plan);
  const now = Date.now();
  const days = planToDays(plan, body.custom_days);

  // Déjà à vie : on ne raccourcit pas, on ne redébite pas. On rouvre
  // seulement si la licence avait été désactivée.
  const earlyDev = await env.DB
    .prepare('SELECT id, customer_id, reseller_id FROM devices WHERE mac = ?')
    .bind(mac).first();
  if (earlyDev && isReseller && earlyDev.reseller_id && earlyDev.reseller_id !== user.sub) {
    return errResp('forbidden', 'This device belongs to another reseller', 403);
  }
  if (earlyDev) {
    const earlyLic = await env.DB
      .prepare('SELECT id, expires_at FROM licenses WHERE device_id = ? AND app_id = ?')
      .bind(earlyDev.id, appId).first();
    if (earlyLic && earlyLic.expires_at == null) {
      if (days !== null) {
        return errResp(
          'already_lifetime',
          'Cet appareil est déjà à vie. Un plan daté ne peut pas le raccourcir.',
          409,
        );
      }
      await env.DB.prepare(
        `UPDATE licenses SET status='active', plan='lifetime', updated_at=? WHERE id=?`,
      ).bind(now, earlyLic.id).run();
      await env.DB.prepare('UPDATE devices SET block_status = NULL WHERE id = ?')
        .bind(earlyDev.id).run();
      let balance = null;
      if (chargeResellerId) {
        const r = await env.DB.prepare('SELECT credit_balance FROM resellers WHERE id = ?')
          .bind(chargeResellerId).first();
        balance = r ? r.credit_balance : null;
      }
      await logAudit(env, request, actor, 'activate.keep_lifetime',
        { type: 'license', id: earlyLic.id }, null, { mac, plan: 'lifetime', cost: 0 });
      await notifyBox(env, mac, 'activate', orderOpts(request));
      return jsonResp({
        ok: true,
        license_id: earlyLic.id,
        device_id: earlyDev.id,
        customer_id: earlyDev.customer_id,
        mac,
        plan: 'lifetime',
        expires_at: null,
        credits_charged: 0,
        credit_balance: balance,
        renewed: false,
        already_lifetime: true,
      }, 200);
    }
  }

  let resellerRow = null;
  if (chargeResellerId) {
    resellerRow = await env.DB
      .prepare('SELECT id, status, credit_balance FROM resellers WHERE id = ?')
      .bind(chargeResellerId).first();
    if (!resellerRow) return errResp('not_found', 'Reseller not found', 404);
    if (resellerRow.status !== 'active') {
      return errResp('reseller_suspended', 'Reseller is suspended', 403);
    }
    if (resellerRow.credit_balance < cost) {
      return errResp('insufficient_credits',
        `Credits insuffisants (besoin ${cost}, solde ${resellerRow.credit_balance})`, 402);
    }
  }


  // 1) Appareil par MAC, sûr en concurrence. Deux premières activations
  //    simultanées de la même MAC ne créent qu'UN appareil (mac UNIQUE +
  //    ON CONFLICT DO NOTHING) et aucun client orphelin : le client créé
  //    pour rien est retiré dans la même transaction.
  let device = await env.DB
    .prepare('SELECT id, customer_id, reseller_id FROM devices WHERE mac = ?')
    .bind(mac).first();
  if (!device) {
    const newCustomerId = genId('cus');
    const newDeviceId = genId('dev');
    await env.DB.batch([
      env.DB.prepare(
        `INSERT INTO customers (id, email, name, phone, reseller_id, notes, created_at, updated_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?)`,
      ).bind(newCustomerId, body.customer_email || null,
             body.customer_name || ('Client ' + mac.slice(-5)),
             null, chargeResellerId, null, now, now),
      env.DB.prepare(
        `INSERT INTO devices (id, customer_id, mac, label, reseller_id, first_seen_at, last_seen_at)
         VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(mac) DO NOTHING`,
      ).bind(newDeviceId, newCustomerId, mac, body.label || null, chargeResellerId, now, now),
      env.DB.prepare(
        'DELETE FROM customers WHERE id = ? AND NOT EXISTS (SELECT 1 FROM devices WHERE customer_id = ?)',
      ).bind(newCustomerId, newCustomerId),
    ]);
    device = await env.DB
      .prepare('SELECT id, customer_id, reseller_id FROM devices WHERE mac = ?')
      .bind(mac).first();
    if (!device) {
      return errResp('activation_conflict', 'Appareil introuvable après création. Réessaie.', 409);
    }
  }
  // Cloisonnement : un revendeur n'active que SES appareils, ou un appareil
  // orphelin qu'il s'approprie (seulement s'il l'est encore).
  if (isReseller && device.reseller_id && device.reseller_id !== user.sub) {
    return errResp('forbidden', 'This device belongs to another reseller', 403);
  }
  const deviceId = device.id;
  const customerId = device.customer_id;
  if (chargeResellerId && !device.reseller_id) {
    await env.DB
      .prepare('UPDATE devices SET reseller_id = ?, last_seen_at = ? WHERE id = ? AND reseller_id IS NULL')
      .bind(chargeResellerId, now, deviceId).run();
  }

  // Interrupteur ALLUMÉ : une licence À VIE déjà active ne se paie
  // pas une deuxième fois.
  const enforceCredits = trialEnforcementOn(env);
  if (enforceCredits) {
    const early = await env.DB
      .prepare('SELECT id, expires_at, status FROM licenses WHERE device_id = ? AND app_id = ?')
      .bind(deviceId, appId)
      .first();
    const alreadyLife = early
      && early.status === 'active'
      && (early.expires_at === null || early.expires_at === undefined);
    if (alreadyLife) {
      await notifyBox(env, mac, 'activate', orderOpts(request));
      return jsonResp({
        ok: true,
        already_lifetime: true,
        license_id: early.id,
        device_id: deviceId,
        customer_id: customerId,
        mac,
        plan: 'lifetime',
        expires_at: null,
        credits_charged: 0,
        credit_balance: resellerRow ? resellerRow.credit_balance : null,
        renewed: false,
      }, 200);
    }
  }

  // 2) ÉCRITURE ATOMIQUE (06/10/2026). Avant : lecture de la date de fin,
  //    calcul en JavaScript, écriture — deux activations simultanées lisaient
  //    la même date (une extension perdue), et débit / licence / journal
  //    étaient des requêtes séparées.
  //    Maintenant UN lot D1 (une transaction) :
  //      [débit conditionnel au solde]
  //      → licence : INSERT … ON CONFLICT DO UPDATE, la nouvelle date est
  //        calculée PAR SQLite à partir de la valeur courante de la ligne
  //        (MAX(fin, maintenant) + durée) : aucune extension perdue ;
  //      → ligne de journal de crédits ; → dégel de l'appareil ;
  //    chaque étape gardée par `changes() = 1` de l'étape précédente : si le
  //    solde ne suffit pas, rien d'autre n'est écrit. Invariant prouvé par
  //    concurrency.e2e.mjs : extensions = débits = réponses 2xx.
  const before = await env.DB
    .prepare('SELECT id, expires_at, status, plan FROM licenses WHERE device_id = ? AND app_id = ?')
    .bind(deviceId, appId).first();
  const addMs = days === null ? null : days * 24 * 60 * 60 * 1000;
  const newLicenseId = genId('lic');
  const charge = !!(chargeResellerId && cost > 0);
  // Débit TOUJOURS conditionnel au solde (06/10/2026), interrupteur ou non :
  // avant, interrupteur coupé, deux activations simultanées passaient le
  // contrôle préalable et faisaient descendre le solde sous zéro.
  const conditional = charge;
  const guard = conditional ? 'changes() = 1' : '1';
  const stmts = [];
  if (charge) {
    stmts.push(env.DB.prepare('UPDATE resellers SET credit_balance = credit_balance - ? WHERE id = ? AND credit_balance >= ?')
      .bind(cost, chargeResellerId, cost));
  }
  const licenseIdx = stmts.length;
  stmts.push(env.DB.prepare(
    `INSERT INTO licenses
       (id, customer_id, device_id, app_id, status, plan, started_at,
        expires_at, auto_renew, reseller_id, created_at, updated_at)
     SELECT ?, ?, ?, ?, 'active', ?, ?, ?, 0, ?, ?, ? WHERE ${guard}
     ON CONFLICT(device_id, app_id) DO UPDATE SET
       status = 'active',
       -- Le libellé du plan suit la durée achetée, sauf :
       --   • licence à vie : elle reste à vie ;
       --   • essai gratuit ajouté à un abonnement PAYÉ encore actif : les
       --     jours s'ajoutent, le plan payé reste (mesuré le 06/10/2026 :
       --     box payée jusqu'en 2027 affichée « trial_7d »).
       plan = CASE
         WHEN licenses.expires_at IS NULL AND ? IS NOT NULL THEN licenses.plan
         WHEN excluded.plan LIKE 'trial%' AND licenses.plan NOT LIKE 'trial%'
              AND licenses.status = 'active' AND licenses.expires_at > ? THEN licenses.plan
         ELSE excluded.plan
       END,
       expires_at = CASE
         WHEN ? IS NULL THEN NULL
         WHEN licenses.expires_at IS NULL THEN NULL
         ELSE MAX(licenses.expires_at, ?) + ?
       END,
       reseller_id = COALESCE(licenses.reseller_id, excluded.reseller_id),
       updated_at = excluded.updated_at
     RETURNING id, expires_at`,
  ).bind(newLicenseId, customerId, deviceId, appId, plan, now,
         addMs === null ? null : now + addMs, chargeResellerId, now, now,
         addMs, now, addMs, now, addMs));
  const ledgerId = genId('cl');
  if (charge) {
    stmts.push(env.DB.prepare(
      `INSERT INTO credit_ledger
         (id, reseller_id, delta, reason, balance_after, ref_license_id,
          ref_device_mac, actor_type, actor_id, note, created_at)
       SELECT ?, ?, ?,
              CASE WHEN (SELECT id FROM licenses WHERE device_id = ? AND app_id = ?) = ? THEN 'activation' ELSE 'renew' END,
              (SELECT credit_balance FROM resellers WHERE id = ?),
              (SELECT id FROM licenses WHERE device_id = ? AND app_id = ?),
              ?, ?, ?, ?, ?
       WHERE changes() = 1`,
    ).bind(ledgerId, chargeResellerId, -cost,
           deviceId, appId, newLicenseId,
           chargeResellerId,
           deviceId, appId,
           mac, actor.type, actor.id, plan, now));
  }
  stmts.push(env.DB.prepare('UPDATE devices SET block_status = NULL WHERE id = ?').bind(deviceId));
  if (idemSlot && idemSlot.key) {
    // MARQUEUR D'ENGAGEMENT dans la même transaction : si le processus meurt
    // après ce lot, un rejeu de la même clé retrouve CE résultat au lieu de
    // réexécuter (et de redébiter). Écrit seulement si l'activation l'est
    // (avec débit : seulement si la ligne de journal existe).
    stmts.push(env.DB.prepare(
      `UPDATE idempotency_keys SET committed_at = ?, commit_ref = json_object(
         'license_id', (SELECT id FROM licenses WHERE device_id = ? AND app_id = ?),
         'expires_at', (SELECT expires_at FROM licenses WHERE device_id = ? AND app_id = ?),
         'renewed', CASE WHEN (SELECT id FROM licenses WHERE device_id = ? AND app_id = ?) = ? THEN 0 ELSE 1 END,
         'device_id', ?, 'customer_id', ?, 'mac', ?, 'plan', ?,
         'credits_charged', ?, 'credit_balance', (SELECT credit_balance FROM resellers WHERE id = ?),
         'trace_id', ?)
       WHERE k = ? AND ${charge ? 'EXISTS (SELECT 1 FROM credit_ledger WHERE id = ?)' : '1 = ?'}`,
    ).bind(Date.now(), deviceId, appId, deviceId, appId, deviceId, appId, newLicenseId,
      deviceId, customerId, mac, plan, chargeResellerId ? cost : 0, chargeResellerId || '',
      correlationId || null, idemSlot.key, charge ? ledgerId : 1));
  }
  const balanceIdx = stmts.length;
  if (charge) {
    stmts.push(env.DB.prepare('SELECT credit_balance FROM resellers WHERE id = ?').bind(chargeResellerId));
  }
  const results = await env.DB.batch(stmts);

  if (conditional && !(results[0] && results[0].meta && results[0].meta.changes)) {
    // Solde insuffisant au moment de l'écriture (course entre activations) :
    // aucune licence, aucune ligne de journal n'a été écrite.
    const fresh = await env.DB.prepare('SELECT credit_balance FROM resellers WHERE id = ?')
      .bind(chargeResellerId).first();
    return errResp('insufficient_credits',
      `Credits insuffisants (besoin ${cost}, solde ${fresh ? fresh.credit_balance : 0})`, 402);
  }
  const licRow = results[licenseIdx] && results[licenseIdx].results && results[licenseIdx].results[0];
  if (!licRow) {
    return errResp('activation_conflict', 'Licence non écrite. Relis la fiche puis réessaie.', 409);
  }
  const licenseId = licRow.id;
  const finalExpiry = licRow.expires_at === undefined ? null : licRow.expires_at;
  const renewed = licenseId !== newLicenseId;
  const balRow = charge && results[balanceIdx] && results[balanceIdx].results
    ? results[balanceIdx].results[0] : null;
  const balanceAfter = charge ? (balRow ? balRow.credit_balance : null)
    : (resellerRow ? resellerRow.credit_balance : null);

  await logAudit(env, request, actor, renewed ? 'activate.renew' : 'activate.create',
    { type: 'license', id: licenseId },
    before ? { status: before.status, plan: before.plan, expires_at: before.expires_at } : null,
    {
      mac, plan, app_id: appId, cost, reseller_id: chargeResellerId,
      status: 'active', expires_at: finalExpiry, device_id: deviceId,
      customer_id: customerId, took_ms: Date.now() - t0, request_id: correlationId,
    });
  const orderId = await notifyBox(env, mac, renewed ? 'renew' : 'activate', orderOpts(request));

  return jsonResp({
    ok: true,
    license_id: licenseId,
    device_id: deviceId,
    customer_id: customerId,
    mac,
    plan,
    expires_at: finalExpiry,
    credits_charged: chargeResellerId ? cost : 0,
    credit_balance: balanceAfter,
    renewed,
    order_id: orderId,
    trace_id: correlationId,
  }, 201);
}
