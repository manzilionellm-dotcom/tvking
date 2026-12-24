// =========================================================
//  api.ts — Client HTTP du Worker API v1
// =========================================================
//  Wrapper minimal autour de fetch() avec :
//    - injection automatique du JWT (Authorization: Bearer …)
//    - JSON encode/decode
//    - gestion d'erreurs typee
//
//  Le JWT est stocke en localStorage sous la cle 'auth_token'.
//  Pas de cookies httpOnly pour la Phase 1 (l'app et l'API sont
//  cross-origin, on resterait coince sur SameSite). On passera
//  a un cookie cross-domain seulement quand le panel et le Worker
//  partageront le meme domaine racine (Phase 2).
// =========================================================

import {
  flagEmoji as flagEmojiSafe,
  interpretHttpResult,
  isAbortError,
  listQuery,
  networkFailureMessage,
} from './robust';

const TOKEN_KEY = 'auth_token';

export { isAbortError };
/// Drapeau ISO2 uniquement. Un code invalide (« ?? ») ne produit plus
/// un caractère illisible.
export function flagEmoji(code: string): string {
  return flagEmojiSafe(code);
}

/// URL de base de l'API. En production le panel est servi par
/// Cloudflare Pages sur un sous-domaine (ex: admin.7themotion.com)
/// et l'API tourne sur seven-motion-backend.workers.dev. On garde
/// la config configurable via VITE_API_BASE.
const API_BASE: string =
  (import.meta.env.VITE_API_BASE as string | undefined) ||
  // Defaut prod : meme origin (si le Worker sert aussi le panel)
  // ou un domaine connu. En dev le proxy Vite redirige /api → :8787.
  '';

/// Lien de TÉLÉCHARGEMENT de l'app à donner au client. Domaine propre
/// dédié (app.7themotion.com → route /vip du Worker, proxy du dernier
/// APK). On NE lit JAMAIS le `download_url` stocké en base (qui pouvait
/// pointer sur un vieux domaine mort). Surchargeable via VITE_DOWNLOAD_URL.
export const DOWNLOAD_URL: string =
  (import.meta.env.VITE_DOWNLOAD_URL as string | undefined) ||
  'https://app.7themotion.com/vip';

/// Code OFFICIEL Downloader (aftv.news) qui pointe sur DOWNLOAD_URL.
/// Le client tape ce numéro dans l'app Downloader (TV / Fire TV) →
/// l'app se télécharge. Permanent. Surchargeable via VITE_DOWNLOADER_CODE.
export const DOWNLOADER_CODE: string =
  (import.meta.env.VITE_DOWNLOADER_CODE as string | undefined) || '7988141';

/// Lien + code Downloader de la version TV (DeFew TV).
export const DOWNLOAD_URL_TV = 'https://app.7themotion.com/tv';
export const DOWNLOADER_CODE_TV = '6248618';

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(t: string | null) {
  if (t) localStorage.setItem(TOKEN_KEY, t);
  else localStorage.removeItem(TOKEN_KEY);
  window.dispatchEvent(new Event('atlas-auth-token'));
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

interface RequestOpts {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE';
  body?: unknown;
  /// Si true, n'attache pas le token (utilise par /auth/login).
  noAuth?: boolean;
  /// Annule la requête précédente (recherche, rafraîchissement).
  signal?: AbortSignal;
  /// En-têtes en plus (ex. `Idempotency-Key` sur une écriture critique).
  headers?: Record<string, string>;
  retried?: boolean;
}

// Clé d'idempotence des écritures critiques : module pur (testé sous node).
import { newIdempotencyKey } from './idempotency';
export { newIdempotencyKey, keepIdempotencyKeyAfter } from './idempotency';

async function request<T = unknown>(
  path: string,
  opts: RequestOpts = {},
): Promise<T> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(opts.headers || {}),
  };
  // Trace de bout en bout (06/10/2026) : chaque écriture porte un
  // X-Request-Id (repris par l'audit, l'ordre box, la trame temps réel et
  // l'accusé de la box) et T0 = heure d'envoi du navigateur.
  const method = opts.method || 'GET';
  if (method !== 'GET') {
    if (!headers['X-Request-Id']) headers['X-Request-Id'] = newIdempotencyKey();
    headers['X-Client-Sent-At'] = String(Date.now());
  }
  if (!opts.noAuth) {
    const token = getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
  }
  let resp: Response;
  try {
    resp = await fetch(`${API_BASE}${path}`, {
      method: opts.method || 'GET',
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: opts.signal,
      credentials: 'include',
      cache: 'no-store',
    });
  } catch (e) {
    // L'annulation n'est pas une panne : l'appelant l'ignore.
    if (isAbortError(e)) throw e;
    throw new ApiError(0, 'network', networkFailureMessage());
  }

  if (resp.status === 401 && !opts.noAuth && !opts.retried) {
    if (await refreshAccess()) return request<T>(path, { ...opts, retried: true });
  }
  const text = await resp.text();
  const read = interpretHttpResult(resp.status, text);
  if (!read.ok) {
    if (read.clearToken) setToken(null);
    throw new ApiError(read.status, read.code, read.message);
  }
  return read.json as T;
}

let refreshing: Promise<boolean> | null = null;
export function refreshAccess(): Promise<boolean> {
  if (refreshing) return refreshing;
  refreshing = (async () => {
    try {
      const response = await fetch(`${API_BASE}/api/v1/auth/refresh`, { method: 'POST', credentials: 'include', cache: 'no-store', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      if (!response.ok) return false;
      const data = await response.json();
      if (typeof data.token !== 'string') return false;
      setToken(data.token); return true;
    } catch { return false; }
    finally { refreshing = null; }
  })();
  return refreshing;
}
export interface ResellerPolicy { max_activations: number | null; allowed_plans: string[]; expires_at: number | null; max_sub_resellers: number; }
export const resellerPolicyApi = {
  get: (id: string) => request<ResellerPolicy>(`/api/v1/resellers/${encodeURIComponent(id)}/limits`),
  save: (id: string, body: ResellerPolicy) => request<ResellerPolicy>(`/api/v1/resellers/${encodeURIComponent(id)}/limits`, {method:'PUT',body}),
  remove: (id: string) => request(`/api/v1/resellers/${encodeURIComponent(id)}`, {method:'DELETE',body:{confirm:id}}),
};
export const securityApi = {
  status: () => request<{enabled: boolean}>('/api/v1/me/2fa'),
  setup: (password: string) => request<{secret: string; uri: string}>('/api/v1/me/2fa/setup', { method:'POST', body:{password} }),
  confirm: (password: string, code: string) => request<{enabled: boolean; recovery_codes: string[]}>('/api/v1/me/2fa/confirm', { method:'POST', body:{password,code} }),
  disable: (password: string, code: string) => request<{enabled: boolean}>('/api/v1/me/2fa/disable', { method:'POST', body:{password,code,recovery:/^[a-f0-9]{16}$/i.test(code)} }),
  logout: () => request('/api/v1/auth/logout', {method:'POST',body:{}}),
  logoutAll: () => request('/api/v1/me/logout-all', {method:'POST',body:{}}),
};

// =========================================================
//  Endpoints typees
// =========================================================

export interface MeUser {
  id: string;
  email: string;
  name: string | null;
  role: string; // 'super_admin' | 'admin' | 'support' | 'reseller'
  level?: string;          // legacy
  permissions?: string[];  // revendeur : droits cochés par l'admin
  credit_balance?: number;
  commission_rate?: number;
  status?: string;
}

/// Liste canonique des droits attribuables à un revendeur (cases à
/// cocher, miroir du backend) + libellés FR pour l'UI admin.
export const RESELLER_CAPS: { key: string; label: string }[] = [
  { key: 'activate', label: 'Activer appareils' },
  { key: 'sources', label: 'Pousser source' },
  { key: 'resellers', label: 'Sous-revendeurs' },
  { key: 'devices', label: 'Voir appareils' },
  { key: 'activations', label: 'Voir activations' },
];
/// true si l'utilisateur courant a la capacité `cap` (admin = tout ;
/// revendeur = uniquement ce que l'admin lui a coché).
export function userCan(user: MeUser | null, cap: string): boolean {
  if (!user) return false;
  if (user.role !== 'reseller') return true;
  return Array.isArray(user.permissions) && user.permissions.includes(cap);
}
export interface AuthLoginResponse {
  token: string;
  user: MeUser;
}

/// Cache module de l'utilisateur courant (rempli au bootstrap / login).
/// Permet a la Sidebar et aux pages de connaitre le role sans contexte
/// React : la valeur est stable pour la duree de la session.
let _currentUser: MeUser | null = null;
export function getCurrentUser(): MeUser | null { return _currentUser; }
export function setCurrentUser(u: MeUser | null) { _currentUser = u; }
export function isOwnerRole(role?: string | null): boolean {
  return role === 'super_admin' || role === 'admin' || role === 'support';
}

export const authApi = {
  login: (email: string, password: string, code?: string, recovery = false) =>
    request<AuthLoginResponse>('/api/v1/auth/login', {
      method: 'POST',
      body: { email, password, code, recovery },
      noAuth: true,
    }),
  // Login d'un compte revendeur (table resellers, role 'reseller').
  resellerLogin: (email: string, password: string, code?: string, recovery = false) =>
    request<AuthLoginResponse>('/api/v1/auth/reseller/login', {
      method: 'POST',
      body: { email, password, code, recovery },
      noAuth: true,
    }),
  me: () => request<{ user: MeUser }>('/api/v1/auth/me'),
  // Auto-inscription revendeur via le lien unique → compte 'pending'.
  resellerSignup: (email: string, password: string, name?: string) =>
    request<{ ok: boolean; pending: boolean }>('/api/v1/auth/reseller/signup', {
      method: 'POST',
      body: { email, password, name },
      noAuth: true,
    }),
};

export interface StatsOverview {
  customers: number;
  devices: number;
  licenses: number;
  active_licenses: number;
  expired_licenses: number;
  expiring_7d?: number;     // abonnements actifs qui expirent sous 7 jours
  apps: number;
  revenue_30d_cents?: number;
  resellers?: number;       // present pour l'owner
  credit_balance?: number;  // present pour un revendeur
}
export const statsApi = {
  overview: () => request<StatsOverview>('/api/v1/stats/overview'),
};

// =========================================================
//  SAUVEGARDE DE LA BASE (export JSON — owner uniquement)
// =========================================================
//  Filet de sécurité : si la base D1 est perdue, on peut restaurer
//  depuis ce dump. Le panel propose un bouton « Télécharger une
//  sauvegarde » qui récupère ce JSON et le sauvegarde en fichier.
export interface BackupDump {
  generatedAt: number;
  version: number;
  tables: Record<string, unknown[]>;
}
export const backupApi = {
  get: () => request<BackupDump>('/api/v1/backup'),
};

export interface App {
  id: string;
  name: string;
  package_name: string;
  primary_color: string | null;
  tagline: string | null;
  default_iptv_server: string | null;
  default_playlist_type: string;
  pricing_json: string | null;
  download_url: string | null;
  is_active: number;
  created_at: number;
  updated_at: number;
}
export const appsApi = {
  list: () => request<{ items: App[] }>('/api/v1/apps'),
  create: (payload: Partial<App>) =>
    request<{ id: string }>('/api/v1/apps', { method: 'POST', body: payload }),
  update: (id: string, payload: Partial<App>) =>
    request<{ updated: number }>(
      `/api/v1/apps/${encodeURIComponent(id)}`,
      { method: 'PATCH', body: payload },
    ),
};

// =========================================================
//  SERVEURS PAR DÉFAUT (proposés dans l'app cliente)
// =========================================================
//  Le client ne saisit jamais d'URL : il choisit « Serveur 1 / 2 / 3… »
//  et tape son code Xtream. On gère ici les URLs (cachées côté app).
export interface DefaultServer {
  id: string;
  label: string;
  url: string;
  position: number;
  enabled: number;
  created_at: number;
  updated_at: number;
}
export const serversApi = {
  list: () => request<{ items: DefaultServer[] }>('/api/v1/servers'),
  create: (payload: {
    label: string;
    url: string;
    position?: number;
    enabled?: boolean;
  }) =>
    request<{ id: string }>('/api/v1/servers', { method: 'POST', body: payload }),
  update: (
    id: string,
    payload: Partial<{
      label: string;
      url: string;
      position: number;
      enabled: boolean;
    }>,
  ) =>
    request<{ updated: number }>(`/api/v1/servers/${id}`, {
      method: 'PATCH',
      body: payload,
    }),
  remove: (id: string) =>
    request<{ deleted: number }>(`/api/v1/servers/${id}`, { method: 'DELETE' }),
};

export interface Customer {
  id: string;
  email: string | null;
  name: string | null;
  phone: string | null;
  reseller_id: string | null;
  created_at: number;
}
export const customersApi = {
  list: (q?: string, page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: Customer[] }>(listQuery('/api/v1/customers', q, page), { signal }),
  create: (payload: Partial<Customer>) =>
    request<{ id: string }>('/api/v1/customers', { method: 'POST', body: payload }),
};

export interface Device {
  id: string;
  customer_id: string;
  mac: string;
  label: string | null;
  reseller_id?: string | null;
  block_status?: string | null; // null/'active' | 'frozen' | 'banned'
  first_seen_at: number;
  last_seen_at: number;
  customer_name?: string | null;
  customer_email?: string | null;
  // Infos appareil remontées par le heartbeat (recensement parc).
  device_model?: string | null;
  android_build?: string | null;
  android_release?: string | null;
  app_build?: number | null;
  app_version?: string | null;
  platform?: string | null;   // 'tv' (DeFew TV) | 'mobile' (The Few)
  // Pays (ISO2) de la dernière connexion, '' si inconnu.
  country?: string | null;
  // Pastille d'accès calculée par le serveur (essai / expiré / activé).
  access?: 'trial' | 'expired' | 'activated' | 'lifetime' | 'frozen' | 'banned' | string;
  access_label?: string;
  access_days_left?: number | null;
  access_ends_at?: number | null;
}
// Abonnement (licence) d'un appareil, vue panel.
export interface DeviceLicense {
  status: string;          // 'active' | 'expired' | 'frozen' | …
  plan: string | null;
  started_at?: number | null;
  expires_at: number | null;
  auto_renew?: number;
}
// Présence live d'un appareil (dernière trace serveur).
export interface DevicePresence {
  online: boolean;
  ip: string;
  country: string;
  channel: string;         // chaîne en cours de visionnage ('' si rien)
  last_seen: number;
}
// Source réellement présente sur la TV (remontée par le heartbeat de l'app).
// Sans mot de passe : le client ne le transmet jamais.
export interface DeviceLocalSource {
  type: 'xtream' | 'm3u';
  name: string;
  server: string;
  username: string;
  channels: number;
  active: boolean;
}
// Fiche 360° agrégée d'un appareil : abonnement + présence + M-Trio +
// inventaire réel des sources sur l'appareil.
export interface DeviceOverview {
  mac: string;
  license: DeviceLicense | null;
  presence: DevicePresence | null;
  sources: DeviceSource[];
  localSources?: DeviceLocalSource[];
}
export const devicesApi = {
  // Pagination serveur (tout-en-un) + drapeau d'essai 7 jours (essai-7-jours).
  list: (q?: string, page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: Device[]; trial_enforced?: boolean }>(listQuery('/api/v1/devices', q, page), { signal }),
  // Fiche 360° d'un appareil (abonnement + présence live + M-Trio) en 1 appel.
  overview: (id: string) =>
    request<DeviceOverview>(`/api/v1/devices/${encodeURIComponent(id)}/overview`),
  // Geler ('frozen'), bannir ('banned') ou reactiver ('active') une MAC.
  setBlock: (id: string, block_status: 'active' | 'frozen' | 'banned') =>
    request<{ updated: number; block_status: string | null }>(
      `/api/v1/devices/${id}`,
      { method: 'PATCH', body: { block_status } },
    ),
  remove: (id: string) =>
    request<{ deleted: number }>(`/api/v1/devices/${id}`, { method: 'DELETE' }),
};

// Association initiale uniquement. Ni le code ni le lien M3U ne passent
// dans l'adresse du navigateur. Le Worker vérifie le rôle et la licence.
export const novatubePairingApi = {
  activate: (body: { code: string; m3u_url: string; label?: string }, signal: AbortSignal) =>
    request<{ ok: boolean; activated: boolean; source_rev: number }>(
      '/api/v1/novatube4k/pairing/activate', { method: 'POST', body, signal },
    ),
};

// Réassociation d'une installation NovaTube : accès super_admin strict côté
// Worker. Le code d'assistance reste en mémoire, jamais dans l'URL ni le stockage.
export interface NovatubeReassociationCapability {
  ok: true;
  supported: true;
  app_id: 'app_novatube4k';
  mac: string;
  // Diagnostic en lecture seule. Son absence (ancien serveur) ne permet
  // jamais d'affirmer que l'installation est vérifiée ou déjà connectée.
  installation_status?: 'verification_required' | 'unknown';
  recovery_pending?: boolean;
  server_now?: number;
  recovery_expires_at?: number | null;
}
export interface NovatubeReassociationPreview {
  ok: true;
  app_id: 'app_novatube4k';
  mac: string;
  server_now: number;
  candidate: {
    request_id: string;
    created_at: number;
    expires_at: number;
    model: string | null;
    app_version: string | null;
    platform: string | null;
  };
}
export interface NovatubeReassociationResult {
  ok: true;
  app_id: 'app_novatube4k';
  mac: string;
  result: 'device_reassociated';
  approved_at: number;
}
export const novatubeReassociationApi = {
  capability: (mac: string, signal?: AbortSignal) =>
    request<NovatubeReassociationCapability>(
      `/api/v1/novatube4k/reassociate?mac=${encodeURIComponent(mac)}`, { signal },
    ),
  preview: (mac: string, code: string, signal?: AbortSignal) =>
    request<NovatubeReassociationPreview>('/api/v1/novatube4k/reassociate/preview', {
      method: 'POST', body: { mac, code }, signal,
    }),
  approve: (mac: string, code: string, requestId: string, signal?: AbortSignal) =>
    request<NovatubeReassociationResult>('/api/v1/novatube4k/reassociate/approve', {
      method: 'POST', body: { mac, code, request_id: requestId }, signal,
    }),
};

export type PanelAlertType = 'new_device' | 'activation' | 'problem';
export type PanelAlertTypes = Record<PanelAlertType, boolean>;
export interface PanelAlertPreferences {
  ok: boolean; enabled: boolean; types: PanelAlertTypes;
  push_available: boolean; public_key: string | null;
}
export interface PanelAlertEvent {
  v: 1; event_id: string; type: PanelAlertType; title: string; message: string;
  url: string; seq: number; created_at: number; read_at: number | null;
  occurrences?: number; priority?: 'P0' | 'P1' | 'P2' | 'P3';
  scope?: 'individual' | 'collective'; recent_devices?: number;
}
export interface AlertPage {
  before?: number; through?: number; incident?: string;
}
export interface PanelAlertSubscription {
  id: string; label: string; enabled: boolean; current_session: boolean;
  created_at: number; consented_at: number; expires_at: number | null;
  last_success_at: number | null; revoked_at: number | null; revoked_reason: string | null;
}
export const panelAlertsApi = {
  preferences: (signal?: AbortSignal) => request<PanelAlertPreferences>('/api/v1/panel-alerts/preferences', { signal }),
  savePreferences: (enabled: boolean, types: PanelAlertTypes) =>
    request<PanelAlertPreferences>('/api/v1/panel-alerts/preferences', { method: 'PUT', body: { enabled, types } }),
  events: (after?: number, signal?: AbortSignal, page: AlertPage = {}) => {
    const params = new URLSearchParams({ limit: '50' });
    // Les anciens Workers ignorent view et retournent les événements bruts.
    if (after != null) params.set('after', String(after));
    else params.set('view', page.incident ? 'history' : 'incidents');
    if (page.before) params.set('before', String(page.before));
    if (page.through) params.set('through', String(page.through));
    if (page.incident) params.set('incident', page.incident);
    return request<{ ok: boolean; items: PanelAlertEvent[]; next_cursor: number; unread_count: number;
      view?: 'incidents'; next_before?: number | null; unread_incidents?: number }
      | { ok: boolean; items: PanelAlertEvent[]; view: 'history'; next_before: number | null }>(
      `/api/v1/panel-alerts/events?${params}`, { signal });
  },
  readIncident: (incident: string) => request<{ ok: boolean; updated: number }>(
    '/api/v1/panel-alerts/read', { method: 'POST', body: { incident } }),
  read: (eventIds: string[]) => request<{ ok: boolean }>('/api/v1/panel-alerts/read', { method: 'POST', body: { event_ids: eventIds } }),
  subscriptions: (signal?: AbortSignal) => request<{ ok: boolean; items: PanelAlertSubscription[] }>('/api/v1/panel-alerts/subscriptions', { signal }),
  subscribe: (subscription: PushSubscriptionJSON, label: string) =>
    request<{ ok: boolean; id: string; enabled: boolean; delivery_confirmed: false; expires_at: number; consented_at: number }>('/api/v1/panel-alerts/subscriptions', {
      method: 'POST', body: { endpoint: subscription.endpoint, keys: subscription.keys,
        expirationTime: subscription.expirationTime ?? null, label, permission: 'granted', consent: true },
    }),
  unsubscribe: (id: string, signal?: AbortSignal) =>
    request<{ ok: boolean }>(`/api/v1/panel-alerts/subscriptions/${encodeURIComponent(id)}`, { method: 'DELETE', signal }),
};

export interface License {
  id: string;
  customer_id: string;
  device_id: string;
  app_id: string;
  status: string;
  plan: string;
  started_at: number;
  expires_at: number | null;
  auto_renew: number;
  customer_name?: string | null;
  customer_email?: string | null;
  device_mac?: string;
  device_label?: string | null;
  app_name?: string;
}
export const licensesApi = {
  list: (page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: License[] }>(listQuery('/api/v1/licenses', undefined, page), { signal }),
  create: (payload: {
    customer_id: string;
    device_id: string;
    app_id: string;
    plan: string;
    custom_days?: number;
    auto_renew?: boolean;
  }) =>
    request<{ id: string; expires_at: number | null }>(
      '/api/v1/licenses',
      { method: 'POST', body: payload },
    ),
  renew: (id: string, plan = '1y', customDays?: number) =>
    request<{ updated: number; expires_at: number | null }>(
      `/api/v1/licenses/${id}/renew`,
      { method: 'POST', body: { plan, custom_days: customDays } },
    ),
};

// =========================================================
//  RESELLERS · CREDITS · ACTIVATION (panel revendeurs)
// =========================================================

/// Profil de l'acteur courant (avec solde de credits si revendeur).
export const meApi = {
  get: () => request<{ user: MeUser }>('/api/v1/me'),
  // Changer SON propre mot de passe (admin ou revendeur).
  changePassword: (current_password: string, new_password: string) =>
    request<{ ok: boolean }>('/api/v1/me/password', {
      method: 'POST',
      body: { current_password, new_password },
    }),
};

export interface Reseller {
  id: string;
  email: string;
  name: string | null;
  status: string;            // 'pending' | 'active' | 'suspended'
  level?: string;            // legacy
  permissions?: string[];    // droits cochés par l'admin
  credit_balance: number;
  commission_rate: number;
  created_at: number;
  devices?: number;
  licenses?: number;
  parent_reseller_id?: string | null;
  sub_resellers?: number;
}
export const resellersApi = {
  list: () => request<{ items: Reseller[] }>('/api/v1/resellers'),
  get: (id: string) => request<Reseller>(`/api/v1/resellers/${id}`),
  create: (payload: {
    email: string;
    password: string;
    name?: string;
    credit_balance?: number;
    status?: 'active' | 'suspended';
    commission_rate?: number;
  }) =>
    request<{ id: string; credit_balance: number }>('/api/v1/resellers', {
      method: 'POST',
      body: payload,
    }),
  update: (id: string, payload: Partial<{
    name: string; status: string; permissions: string[];
    commission_rate: number; password: string;
  }>) =>
    request<{ updated: number }>(`/api/v1/resellers/${id}`, {
      method: 'PATCH',
      body: payload,
    }),
};

export interface CreditEntry {
  id: string;
  delta: number;
  reason: string;            // 'issue'|'activation'|'renew'|'adjust'|'refund'
  balance_after: number;
  ref_device_mac: string | null;
  ref_license_id: string | null;
  note: string | null;
  created_at: number;
}
export const creditsApi = {
  // Emettre (montant positif) ou retirer (negatif) des credits a un revendeur.
  issue: (resellerId: string, amount: number, note?: string) =>
    request<{ credit_balance: number; delta: number }>(
      `/api/v1/resellers/${resellerId}/credits`,
      { method: 'POST', body: { amount, note } },
    ),
  history: (resellerId: string) =>
    request<{ items: CreditEntry[] }>(`/api/v1/resellers/${resellerId}/credits`),
};

export interface ActivateResult {
  ok: boolean;
  license_id: string;
  device_id: string;
  customer_id: string;
  mac: string;
  plan: string;
  expires_at: number | null;
  credits_charged: number;
  credit_balance: number | null;
  renewed: boolean;
}
// Source IPTV assignée à un appareil par sa MAC (poussée à l'app).
export interface DeviceSourceInput {
  type: 'xtream' | 'm3u';
  label?: string | null;
  server_url?: string | null;
  username?: string | null;
  password?: string | null;
  m3u_url?: string | null;
  epg_url?: string | null;
  /// `false` = liste éteinte (la box la masque sans l'effacer).
  enabled?: boolean | null;
}
export interface DeviceSource extends DeviceSourceInput {
  mac?: string;
  updated_at?: number;
  /// « panel » = poussée ici ; « self » = ajoutée par le client sur sa TV.
  origin?: string | null;
  /// Identifiant serveur d'une liste du client (sert à la retirer).
  id?: string | null;
}

export interface TrialExtendResult {
  ok: boolean;
  mac: string;
  days: number;
  previous_until: number | null;
  trial_until: number;
}

export const activateApi = {
  // Active une MAC (owner ou revendeur). Cree/renouvelle la licence et
  // debite les credits du revendeur selon le cout du plan. Si `source`
  // est fourni, on l'assigne a la MAC (l'app la chargera automatiquement).
  activate: (payload: {
    mac: string;
    plan: string;
    app_id?: string;
    label?: string;
    customer_name?: string;
    customer_email?: string;
    custom_days?: number;
    reseller_id?: string;
    source?: DeviceSourceInput;
  }, idempotencyKey?: string) =>
    request<ActivateResult>('/api/v1/activate', {
      method: 'POST',
      body: payload,
      headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : undefined,
    }),

  // Prolonge l'essai d'une MAC déjà connue de N jours.
  // Réservé à l'administrateur (le Worker refuse un revendeur).
  extendTrial: (mac: string, days: number) =>
    request<TrialExtendResult>('/api/v1/trial-extend', {
      method: 'POST',
      body: { mac, days },
    }),
};

// Source assignée par MAC (gérée indépendamment de l'activation).
export const sourcesApi = {
  /// Retire une liste ajoutée par le client lui-même (origin « self »).
  /// La box est prévenue : elle l'efface à la seconde.
  removeClientList: (mac: string, id: string) =>
    request<{ ok: boolean; remaining?: number }>(
      `/api/v1/sources/${encodeURIComponent(mac)}/self/${encodeURIComponent(id)}`,
      { method: 'DELETE' },
    ),
  // Le worker renvoie le TRIO complet (`sources`) + la 1re source (`source`,
  // rétro-compat). On expose les deux : `sources` sert au panel pour montrer
  // « tout ce que le client a dans le ventre » à partir de sa MAC.
  get: (mac: string) =>
    request<{ mac: string; source: DeviceSource | null; sources?: DeviceSource[] }>(
      `/api/v1/sources/${encodeURIComponent(mac)}`,
    ),
  set: (mac: string, source: DeviceSourceInput) =>
    request<{ ok: boolean; mac: string }>(
      `/api/v1/sources/${encodeURIComponent(mac)}`,
      { method: 'PUT', body: { source } },
    ),
  // TRIO : pousse 1 à 3 sources d'un coup sur une même MAC. Le client
  // les charge toutes et bascule entre elles dans l'app.
  // Réponse : `order_id` = l'ordre envoyé à la box (suivi par ordersApi).
  setMany: (mac: string, sources: DeviceSourceInput[]) =>
    request<{ ok: boolean; mac: string; count: number; rev?: number; order_id?: string | null }>(
      `/api/v1/sources/${encodeURIComponent(mac)}`,
      { method: 'PUT', body: { sources } },
    ),
  clear: (mac: string) =>
    request<{ ok: boolean; mac: string; rev?: number; order_id?: string | null }>(
      `/api/v1/sources/${encodeURIComponent(mac)}`,
      { method: 'DELETE' },
    ),
  // REMISE À NEUF : retire toutes les listes (panel et client) et ordonne à
  // la box d'effacer listes, chaînes, favoris, historique et guide. La
  // licence reste. La box relit ensuite ses listes (vides) : le revendeur
  // en renvoie une avec « Activation à distance » ou « Liste de chaînes ».
  reset: (mac: string) =>
    request<{ ok: boolean; mac: string; reset_at: number }>(
      `/api/v1/sources/${encodeURIComponent(mac)}/reset`,
      { method: 'POST' },
    ),
};

// =========================================================
//  ANNONCES (notifications broadcast — owner uniquement)
// =========================================================
//  L'owner écrit un message → toutes les apps l'affichent comme une
//  notification douce à leur prochaine ouverture. Réservé super_admin.
/** Catégories d'annonce (pilotent icône + couleur dans l'app). */
export type AnnouncementKind = 'nouveaute' | 'promo' | 'info' | 'maintenance';

export interface Announcement {
  id: number;
  title: string;
  body: string;
  url: string;
  kind?: string;
  cta?: string;
  country?: string;
  expires_at?: number;
  active?: number; // 1 = active (affichée), 0 = désactivée
  created_at: number;
}
export interface BlackBoxJournal {
  mac: string;
  text: string;
  updated_at: number;
}

/// Journal technique d'une box (boîte noire), déjà filtré côté app
/// et côté Worker. `ask` demande à la box d'en renvoyer un.
// Chronologie client et latence mesurée (Worker, 06/10/2026).
export interface TimelineEvent {
  at: number;
  source: 'audit' | 'order' | 'revision';
  type: string;
  trace_id?: string | null;
  order_id?: string;
  mac?: string;
  kind?: string;
  config_rev?: number | null;
  rev?: number;
  result?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  late_ack?: boolean;
  box_time?: number | null;
  actor?: string;
}
export interface TimelineResult {
  query_kind: string;
  days: number;
  devices: { id: string; mac: string; customer_id: string }[];
  traces: string[];
  events: TimelineEvent[];
  box_journals: { mac: string; uploaded_at: number; clock: string; lines: { line: string; trace_id: string | null }[] }[];
}
export interface LatencySegment { n: number; p50: number | null; p95: number | null; p99: number | null }
export interface LatencyResult {
  window_hours: number;
  ops: Record<string, { orders: number; states: Record<string, number>; segments: Record<string, LatencySegment> }>;
  clock_note: string;
}
export const traceApi = {
  timeline: (q: string, days = 7) =>
    request<TimelineResult>(`/api/v1/timeline?q=${encodeURIComponent(q)}&days=${days}`),
  latency: (hours = 24) =>
    request<LatencyResult>(`/api/v1/metrics/latency?hours=${hours}`),
};

// Ordres envoyés aux box et leur état RÉEL (accusés de la box).
export interface OrderView {
  order_id: string;
  mac: string;
  kind: string;
  state: string;
  config_rev?: number | null;
  applied_rev?: number | null;
  result?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  created_at?: number;
}
export const ordersApi = {
  list: (mac: string) =>
    request<{ items: OrderView[] }>(`/api/v1/orders?mac=${encodeURIComponent(mac)}`),
};

export const blackboxApi = {
  get: (mac: string, signal?: AbortSignal) =>
    request<BlackBoxJournal>(`/api/v1/blackbox/${encodeURIComponent(mac)}`, { signal }),
  ask: (mac: string) =>
    request<{ ok: boolean; requested_at: number }>(
      `/api/v1/blackbox/${encodeURIComponent(mac)}/ask`,
      { method: 'POST' },
    ),
};

export const announcementsApi = {
  list: () => request<{ items: Announcement[] }>('/api/v1/announcements'),
  create: (payload: {
    title: string;
    body: string;
    url?: string;
    kind?: string;
    cta?: string;
    country?: string;
    durationMin?: number;
  }) =>
    request<{ ok: boolean; id: number | null }>('/api/v1/announcements', {
      method: 'POST',
      body: payload,
    }),
  clear: () =>
    request<{ ok: boolean }>('/api/v1/announcements', { method: 'DELETE' }),
  remove: (id: number) =>
    request<{ ok: boolean }>(`/api/v1/announcements/${id}`, {
      method: 'DELETE',
    }),
  // Active / désactive une annonce sans la supprimer.
  setActive: (id: number, active: boolean) =>
    request<{ ok: boolean; active: boolean }>(`/api/v1/announcements/${id}`, {
      method: 'PATCH',
      body: { active },
    }),
  // Interrupteur GLOBAL : coupe / réactive toutes les notifications.
  getSettings: () =>
    request<{ enabled: boolean }>('/api/v1/announcements/settings'),
  setSettings: (enabled: boolean) =>
    request<{ ok: boolean; enabled: boolean }>('/api/v1/announcements/settings', {
      method: 'PUT',
      body: { enabled },
    }),
};

// =========================================================
//  ACCUEIL DYNAMIQUE (Centre de contrôle, Module 1/8)
// =========================================================
//  Pilote l'ordre / visibilité / ruban / vedette des sections de
//  l'accueil de l'app, en temps réel et sans mise à jour de store.
export interface HomeSection {
  key: string;
  position: number;
  enabled: number;
  ribbon: string;
  featured: number;
  updated_at?: number;
}
export interface HomeLayoutSnapshot {
  id: number;
  label: string;
  created_at: number;
}
/** Rubans disponibles ('' = aucun). Aligné avec HOME_RIBBONS (worker). */
export const HOME_RIBBONS: string[] = [
  '', 'NOUVEAU', 'POPULAIRE', 'EXCLUSIF', 'EN DIRECT', 'VIP',
  'COUPE DU MONDE', 'EURO 2028', 'UFC', 'CHAMPIONS LEAGUE',
];
/** Libellés lisibles des sections connues (clé → nom affiché). */
export const HOME_SECTION_LABELS: Record<string, string> = {
  recent: 'Récemment regardé',
  favorites: 'Favoris',
  sport: 'Sport',
  entertainment: 'Divertissement',
  info: 'Info',
  kids: 'Enfants',
  general: 'Général',
  cinema: 'Cinéma & Séries (verrouillé)',
};
export const homeLayoutApi = {
  get: () =>
    request<{ items: HomeSection[]; version: number }>('/api/v1/home-layout'),
  save: (items: HomeSection[], label?: string) =>
    request<{ ok: boolean; items: HomeSection[]; version: number }>(
      '/api/v1/home-layout',
      { method: 'PUT', body: { items, label } },
    ),
  history: () =>
    request<{ items: HomeLayoutSnapshot[] }>('/api/v1/home-layout/history'),
  restore: (id: number) =>
    request<{ ok: boolean }>('/api/v1/home-layout/restore', {
      method: 'POST',
      body: { id },
    }),
};

// =========================================================
//  MISE À JOUR FORCÉE (bouton du panel)
// =========================================================
//  « Forcer » bloque toutes les apps PLUS ANCIENNES que le dernier
//  build connu, jusqu'à ce qu'elles se mettent à jour. minBuildTs en
//  secondes ; 0 = désactivé.
export const forceUpdateApi = {
  get: (platform?: string) =>
    request<{ minBuildTs: number; latestBuildTs: number }>(`/api/v1/force-update${_plat(platform)}`),
  force: (platform?: string) =>
    request<{ ok: boolean; minBuildTs: number }>(`/api/v1/force-update${_plat(platform)}`, {
      method: 'POST',
      body: { action: 'force' },
    }),
  disable: (platform?: string) =>
    request<{ ok: boolean; minBuildTs: number }>(`/api/v1/force-update${_plat(platform)}`, {
      method: 'POST',
      body: { action: 'disable' },
    }),
};

// =========================================================
//  FAVORI DU JOUR (chaîne mise en avant)
// =========================================================
export const featuredApi = {
  get: () => request<{ name: string; note: string }>('/api/v1/featured'),
  set: (name: string, note: string) =>
    request<{ ok: boolean; name: string; note: string }>('/api/v1/featured', {
      method: 'POST',
      body: { name, note },
    }),
};

// =========================================================
//  THÈME DE L'APP (nom affiché + couleur d'accent + fond)
// =========================================================
//  L'owner personnalise l'app à distance : son NOM (ex. « WorldCup2026 »)
//  et sa COULEUR d'accent. L'app lit /api/theme au démarrage et s'adapte
//  sans mise à jour de store. Valeurs vides = défauts (BLACK7 ROYAL, braise).
export interface ThemeConfig {
  appName: string;
  accent: string; // '#RRGGBB' ou '' (défaut braise)
  bg: string;     // 'dark' | 'light' | '' (défaut sombre)
}
export interface ThemeRule {
  enabled: boolean;
  label: string;
  month: number | null;   // 1-12 = tout le mois
  from: string | null;    // 'MMDD'
  to: string | null;      // 'MMDD'
  accent: string;         // '#RRGGBB' ou ''
  bg: 'dark' | 'light' | '';
  appName: string;
}
/// '' (mobile) ou '?platform=tv' (DeFew TV).
const _plat = (p?: string) => (p === 'tv' ? '?platform=tv' : '');
export const themeApi = {
  get: (platform?: string) =>
    request<ThemeConfig>(`/api/v1/theme${_plat(platform)}`),
  save: (cfg: { appName: string; accent: string; bg: string }, platform?: string) =>
    request<{ ok: boolean } & ThemeConfig>(`/api/v1/theme${_plat(platform)}`, {
      method: 'PUT',
      body: cfg,
    }),
  getAutomations: (platform?: string) =>
    request<{ rules: ThemeRule[] }>(`/api/v1/theme/automations${_plat(platform)}`),
  saveAutomations: (rules: ThemeRule[], platform?: string) =>
    request<{ ok: boolean; rules: ThemeRule[] }>(
      `/api/v1/theme/automations${_plat(platform)}`,
      { method: 'PUT', body: { rules } },
    ),
};

// =========================================================
//  HISTORIQUE DES MODIFICATIONS (audit log) — owner
// =========================================================
export interface AuditLog {
  id: string;
  actor_type: string;
  actor_id: string;
  action: string;
  target_type: string | null;
  target_id: string | null;
  before_json: string | null;
  after_json: string | null;
  created_at: number;
}
export const auditApi = {
  list: (page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: AuditLog[] }>(listQuery('/api/v1/audit-logs', undefined, page), { signal }),
};

// =========================================================
//  CARNET DE RÉFÉRENCES — MAC activées + username(s) Xtream
// =========================================================
export interface ActivationReference {
  mac: string;
  customer_name: string | null;
  usernames: string[];     // username(s) Xtream, SANS mot de passe
  servers: string[];       // serveur(s) Xtream (base url)
  status: string;          // 'active'|'expired'|'frozen'|'banned'|'none'
  label: string | null;
  updated_at: number | null;
}
export const referencesApi = {
  list: (page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<{ items: ActivationReference[] }>(
      listQuery('/api/v1/references', undefined, page), { signal },
    ),
};

// =========================================================
//  TRANSFERT d'abonnement (changement d'appareil)
// =========================================================
export const transferApi = {
  transfer: (oldMac: string, newMac: string, label?: string) =>
    request<{ ok: boolean; old_mac: string; new_mac: string; moved_licenses: number }>(
      '/api/v1/transfer',
      { method: 'POST', body: { old_mac: oldMac, new_mac: newMac, label } },
    ),
};

// =========================================================
//  Familles — une ligne (source) partagée par plusieurs appareils
// =========================================================
export interface FamilySource {
  type: 'xtream' | 'm3u';
  label?: string | null;
  server_url?: string | null;
  username?: string | null;
  password?: string | null;
  m3u_url?: string | null;
  epg_url?: string | null;
}
export interface Family {
  id: string;
  name: string;
  source: FamilySource | null;
  member_count?: number;
  created_at: number;
}
export interface FamilyMember {
  mac: string;
  label: string | null;
  created_at: number;
}
export interface FamilyLink {
  id: string;
  token: string;
  label: string | null;
  created_at: number;
}

/// URL publique d'un lien M3U de famille (à donner au membre). Le jeton
/// est résolu par le Worker → playlist de la source unique de la famille.
export function m3uLinkUrl(token: string): string {
  return `${API_BASE}/api/m3u/${token}`;
}

export const familiesApi = {
  list: () => request<{ items: Family[] }>('/api/v1/families'),
  create: (name: string, source: FamilySource) =>
    request<{ ok: boolean; family: Family }>('/api/v1/families', {
      method: 'POST',
      body: { name, source },
    }),
  get: (id: string) =>
    request<{ family: Family; members: FamilyMember[]; links: FamilyLink[] }>(
      `/api/v1/families/${id}`,
    ),
  remove: (id: string) =>
    request<{ ok: boolean }>(`/api/v1/families/${id}`, { method: 'DELETE' }),
  addMember: (id: string, mac: string, label?: string, plan?: string) =>
    request<{ ok: boolean; mac: string }>(`/api/v1/families/${id}/members`, {
      method: 'POST',
      body: { mac, label, plan },
    }),
  removeMember: (id: string, mac: string) =>
    request<{ ok: boolean }>(
      `/api/v1/families/${id}/members/${encodeURIComponent(mac)}`,
      { method: 'DELETE' },
    ),
  createLink: (id: string, label?: string) =>
    request<FamilyLink>(`/api/v1/families/${id}/links`, {
      method: 'POST',
      body: { label },
    }),
  deleteLink: (id: string, linkId: string) =>
    request<{ ok: boolean }>(`/api/v1/families/${id}/links/${linkId}`, {
      method: 'DELETE',
    }),
};

// =========================================================
//  PUB VIDÉO AU DÉMARRAGE (jouée quand le client ouvre l'app)
// =========================================================
export interface AdConfig {
  enabled: boolean;
  url: string;
  skip: number;   // secondes avant que « Passer » apparaisse
  freq: string;   // 'always' | 'daily'
}
export const adApi = {
  get: () => request<AdConfig>('/api/v1/ad'),
  save: (cfg: { enabled: boolean; url: string; skip: number; freq: string }) =>
    request<{ ok: boolean } & AdConfig>('/api/v1/ad', { method: 'PUT', body: cfg }),
};

// =========================================================
//  TARIFS (prix affichés dans l'app + essai + promo/bonus)
// =========================================================
//  L'owner fixe les prix EN € (à vie / 1 an), la durée de l'essai gratuit,
//  et un message promo/bonus optionnel (« 1 acheté = 1 offert »). L'app lit
//  /api/pricing au démarrage et affiche le bloc « Nos offres ».
export interface PricingConfig {
  currency: string;     // ex. '€'
  lifetime: string;     // ex. '9,9'
  yearly: string;       // ex. '4,9'
  trialDays: number;    // ex. 7
  promoEnabled: boolean;
  promoMessage: string;
  // Écran « essai terminé ». Vides = texte intégré de l'app.
  blockTitleFr?: string;
  blockBodyFr?: string;
  blockTitleEn?: string;
  blockBodyEn?: string;
  // Lien https. Vide = pas de nouveau lien (WhatsApp / site déjà connus).
  payUrl?: string;
  // Lecture seule : variable d'environnement du Worker.
  trialEnforced?: boolean;
}
export const pricingApi = {
  get: () => request<PricingConfig>('/api/v1/pricing'),
  save: (cfg: PricingConfig) =>
    request<{ ok: boolean } & PricingConfig>('/api/v1/pricing', {
      method: 'PUT',
      body: cfg,
    }),
  // Donne `days` jours (7 par défaut) à TOUS les appareils actifs, puis le
  // paywall revient automatiquement. Action ponctuelle de bascule payante.
  grantTrialAll: (days: number) =>
    request<{ ok: boolean; days: number; updated: number }>(
      '/api/v1/grant-trial-all',
      { method: 'POST', body: { days } },
    ),
};

// =========================================================
//  AVIS CLIENTS (invitation + avis reçus)
// =========================================================
export interface FeedbackPrompt {
  enabled: boolean;
  message: string;
}
export interface FeedbackItem {
  id: number;
  mac: string | null;
  country: string | null;
  rating: number;
  message: string;
  created_at: number;
}
export const feedbackApi = {
  getPrompt: () => request<FeedbackPrompt>('/api/v1/feedback-prompt'),
  savePrompt: (cfg: { enabled: boolean; message: string }) =>
    request<{ ok: boolean } & FeedbackPrompt>('/api/v1/feedback-prompt', {
      method: 'PUT',
      body: cfg,
    }),
  list: () => request<{ items: FeedbackItem[] }>('/api/v1/feedback'),
};

// =========================================================
//  APPS EN LIGNE (présence : IP + pays via Cloudflare)
// =========================================================
export interface OnlineDevice {
  mac: string;
  ip: string;
  country: string;
  lastSeen: number;
  channel?: string;   // chaîne en cours de visionnage (vide si rien)
  quality?: number | null;   // qualité de lecture 0–100 (null = non mesurée)
  device_model?: string;
  platform?: string;
  app_version?: string;
}
export interface OnlineSnapshot {
  onlineCount: number;
  todayCount: number;
  byCountry: Record<string, number>;
  items: OnlineDevice[];
}
// ---- Pilotage (santé, ventes, fraude) : lecture seule, owner ----
export interface InsightStat { key: string; count: number; quality: number }
export interface InsightCount { key: string; count: number }
export interface InsightPerson {
  mac: string; plan: string; expires_at: number; customer: string; reseller: string;
}
export interface Insights {
  generated_at: number;
  unavailable: string[];
  health: {
    watching: number; bad: number; quality: number | null; alert: boolean;
    byChannel: InsightStat[]; byCountry: InsightStat[]; byVersion: InsightStat[];
  };
  money: {
    newPaid30: number; perDay: { day: number; count: number }[];
    byPlan: InsightCount[]; byReseller: InsightCount[];
    paidActive: number; paidExpired: number;
    expiring: InsightPerson[]; lost: InsightPerson[];
    resellerActivations30: number; resellerRenewals30: number;
  };
  fraud: { sameBox: { id: string; count: number; macs: string[] }[] };
}
export const insightsApi = {
  get: (signal?: AbortSignal) => request<Insights>('/api/v1/insights', { signal }),
};

export const onlineApi = {
  get: (page?: { limit?: number; offset?: number }, signal?: AbortSignal) =>
    request<OnlineSnapshot>(listQuery('/api/v1/online', undefined, page), { signal }),
};

// Liste de pays (ISO2 → nom FR) pour le ciblage des annonces. Drapeau
// dérivé du code ISO via flagEmoji(). Liste volontairement large mais
// non exhaustive ; '' = tout le monde.
export const COUNTRIES: { code: string; name: string }[] = [
  { code: 'SE', name: 'Suède' }, { code: 'NO', name: 'Norvège' },
  { code: 'DK', name: 'Danemark' }, { code: 'FI', name: 'Finlande' },
  { code: 'FR', name: 'France' }, { code: 'BE', name: 'Belgique' },
  { code: 'CH', name: 'Suisse' }, { code: 'DE', name: 'Allemagne' },
  { code: 'NL', name: 'Pays-Bas' }, { code: 'GB', name: 'Royaume-Uni' },
  { code: 'ES', name: 'Espagne' }, { code: 'IT', name: 'Italie' },
  { code: 'PT', name: 'Portugal' }, { code: 'IE', name: 'Irlande' },
  { code: 'US', name: 'États-Unis' }, { code: 'CA', name: 'Canada' },
  { code: 'MA', name: 'Maroc' }, { code: 'DZ', name: 'Algérie' },
  { code: 'TN', name: 'Tunisie' }, { code: 'SN', name: 'Sénégal' },
  { code: 'CI', name: "Côte d'Ivoire" }, { code: 'TR', name: 'Turquie' },
  { code: 'SA', name: 'Arabie saoudite' }, { code: 'AE', name: 'Émirats' },
  { code: 'QA', name: 'Qatar' }, { code: 'EG', name: 'Égypte' },
  { code: 'AU', name: 'Australie' }, { code: 'BR', name: 'Brésil' },
];

export interface PlanCost { plan: string; credits: number; }
export const planCostsApi = {
  list: () => request<{ items: PlanCost[] }>('/api/v1/plan-costs'),
  update: (costs: Record<string, number>) =>
    request<{ updated: number }>('/api/v1/plan-costs', {
      method: 'PUT',
      body: { costs },
    }),
};
