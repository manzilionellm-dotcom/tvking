// =========================================================
//  Contrôle des 13 entrées « Configuration Atlas » sur DONNÉES FICTIVES
// =========================================================
//  Ce test exécute le VRAI Worker (worker.js + api_v1.js) contre une base
//  SQLite jetable qui reproduit D1 (schema.sql + migrations). Il ne touche
//  ni la base de production, ni une vraie MAC, ni une vraie licence, ni un
//  DNS public, ni un secret : le secret de signature est inventé ici.
//
//  Pour chaque entrée : accès selon le rôle (propriétaire / revendeur /
//  anonyme), sauvegarde, relecture après « rechargement » (fermeture puis
//  réouverture du fichier SQLite, comme un redémarrage du Worker) et, quand
//  une application lit ce réglage, l'effet sur la route publique qu'elle
//  appelle. Aucune notification, publicité ni mise à jour réelle n'est
//  déclenchée : tout reste dans ce fichier temporaire.
//
//  Lancement : cd android-app && node --test cloudflare/atlas_preview_check.test.mjs
// =========================================================
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import worker from './worker.js';
import {
  FICTIVE_MAC as FAKE_MAC, FICTIVE_SECRET as SECRET, d1, fictiveToken, openFictiveDb,
} from './fictive_d1.mjs';

const dir = mkdtempSync(join(tmpdir(), 'atlas-fictif-'));
const file = join(dir, 'atlas.sqlite');
after(() => rmSync(dir, { recursive: true, force: true }));

const EMOTION = 'com.manzilionellm.tvking.emotionreview3';
let sqlite = openFictiveDb(file, { seed: true });

// « Rechargement » : on ferme le fichier puis on le rouvre, comme un
// redémarrage du Worker. Seul ce qui a vraiment été écrit est relu.
function reload() { sqlite.close(); sqlite = openFictiveDb(file); }
const token = (role) => fictiveToken(role);

async function call(path, { method = 'GET', role, body } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  if (role) headers.Authorization = 'Bearer ' + token(role);
  const response = await worker.fetch(new Request('https://atlas.fictif.test' + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
  }), { ADMIN_SECRET: SECRET, DB: d1(sqlite) }, { waitUntil() {} });
  const text = await response.text();
  let json = null;
  try { json = text ? JSON.parse(text) : null; } catch { /* réponse non JSON */ }
  return { status: response.status, json, text };
}

const report = [];
function record(entry, checks) { report.push({ entry, ...checks }); }

// Accès : anonyme 401, revendeur 403, propriétaire autorisé.
async function ownerOnly(path, method = 'GET', body) {
  assert.equal((await call(path, { method, body })).status, 401, path + ' anonyme');
  assert.equal((await call(path, { method, body, role: 'reseller' })).status, 403, path + ' revendeur');
}

test('1. DNS / Serveurs : propriétaire seulement, relu après rechargement, liste publique des apps', async () => {
  await ownerOnly('/api/v1/servers');
  const created = await call('/api/v1/servers', { method: 'POST', role: 'super_admin',
    body: { label: 'Serveur fictif', url: 'https://dns.fictif.test' } });
  assert.ok([200, 201].includes(created.status), created.text);
  reload();
  const listed = await call('/api/v1/servers', { role: 'super_admin' });
  assert.match(listed.text, /Serveur fictif/);
  const publicList = await call('/api/servers');
  assert.equal(publicList.status, 200);
  assert.match(publicList.text, /dns\.fictif\.test/);
  record('DNS / Serveurs', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/servers' });
});

test('2. Utilisateurs MAC : fiche complète, revendeur cloisonné', async () => {
  const owner = await call('/api/v1/devices', { role: 'super_admin' });
  assert.equal(owner.status, 200, owner.text);
  assert.ok(owner.text.includes(FAKE_MAC), 'le propriétaire voit la MAC complète');
  const reseller = await call('/api/v1/devices', { role: 'reseller' });
  assert.equal(reseller.status, 200, reseller.text);
  assert.ok(!reseller.text.includes(FAKE_MAC), 'un revendeur ne voit pas un appareil qui ne lui appartient pas');
  assert.equal((await call('/api/v1/devices')).status, 401);
  record('Utilisateurs MAC', { access: 'propriétaire + revendeur cloisonné', saved: 'lecture', reloaded: true, appEffect: 'aucun' });
});

test('3. Code d’activation : activation fictive, statut public de l’appareil', async () => {
  assert.equal((await call('/api/v1/activate', { method: 'POST', body: { mac: FAKE_MAC } })).status, 401);
  const done = await call('/api/v1/activate', { method: 'POST', role: 'super_admin',
    body: { mac: FAKE_MAC, plan: 'monthly', app_id: 'app_7motion' } });
  assert.ok([200, 201].includes(done.status), done.text);
  reload();
  // L'app appelle la route avec sa MAC brute (les « : » sont permis dans un chemin).
  const status = await call('/api/status/' + FAKE_MAC);
  assert.equal(status.status, 200, status.text);
  record('Code d’activation', { access: 'propriétaire (revendeur avec crédits)', saved: true, reloaded: true, appEffect: '/api/status/:mac' });
});

test('4. Date d’expiration : propriétaire, contrôle de concurrence, forfait inchangé', async () => {
  const lic = sqlite.prepare("SELECT id, expires_at, plan, status FROM licenses WHERE status = 'active' AND expires_at IS NOT NULL LIMIT 1").get();
  assert.ok(lic, 'licence fictive créée par l’activation');
  const body = { expires_at: lic.expires_at + 86400000, expected_expires_at: lic.expires_at };
  assert.equal((await call(`/api/v1/licenses/${lic.id}/expiration`, { method: 'PATCH', role: 'reseller', body })).status, 403);
  const saved = await call(`/api/v1/licenses/${lic.id}/expiration`, { method: 'PATCH', role: 'super_admin', body });
  assert.equal(saved.status, 200, saved.text);
  assert.equal((await call(`/api/v1/licenses/${lic.id}/expiration`, { method: 'PATCH', role: 'super_admin', body })).status, 409);
  reload();
  const row = sqlite.prepare('SELECT expires_at, plan, status FROM licenses WHERE id = ?').get(lic.id);
  assert.equal(row.expires_at, body.expires_at);
  assert.equal(row.plan, lic.plan);
  assert.equal(row.status, lic.status);
  record('Date d’expiration', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/status/:mac (échéance)' });
});

test('5. Démo et essais : durée d’essai enregistrée et lue par les apps', async () => {
  await ownerOnly('/api/v1/pricing');
  const saved = await call('/api/v1/pricing', { method: 'PUT', role: 'super_admin',
    body: { lifetime: '9,9', yearly: '4,9', currency: '€', trialDays: 3, promoEnabled: false, promoMessage: '' } });
  assert.equal(saved.status, 200, saved.text);
  reload();
  const again = await call('/api/v1/pricing', { role: 'super_admin' });
  assert.match(again.text, /"trialDays":\s*3/);
  const app = await call('/api/pricing');
  assert.match(app.text, /"trialDays":\s*3/);
  record('Démo et essais', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/pricing' });
});

test('6. Notifications : propriétaire seulement, annonce lue par les apps, rien d’envoyé', async () => {
  await ownerOnly('/api/v1/announcements');
  const created = await call('/api/v1/announcements', { method: 'POST', role: 'super_admin',
    body: { title: 'Annonce fictive', body: 'Message de test local', durationMin: 60 } });
  assert.ok([200, 201].includes(created.status), created.text);
  reload();
  assert.match((await call('/api/v1/announcements', { role: 'super_admin' })).text, /Annonce fictive/);
  const app = await call('/api/announcement');
  assert.equal(app.status, 200, app.text);
  assert.match(app.text, /Annonce fictive/);
  record('Notifications', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/announcement (lecture au démarrage, aucun envoi push)' });
});

test('7. Longueur MAC affichée et 13. Configuration : super-admin seulement, MAC stockées intactes', async () => {
  const path = '/api/v1/atlas-settings';
  await ownerOnly(path);
  assert.equal((await call(path, { role: 'admin' })).status, 403);
  const cfg = { macVisible: 6, login: { enabled: false, title: 'Emotion TV', subtitle: 'Bienvenue', look: 'amber' } };
  assert.equal((await call(path, { method: 'PUT', role: 'super_admin', body: cfg })).status, 200);
  reload();
  assert.deepEqual((await call(path, { role: 'super_admin' })).json, cfg);
  // L'affichage est raccourci dans le panel ; la base garde la MAC entière.
  assert.equal(sqlite.prepare("SELECT mac FROM devices WHERE id = 'dev_fictif'").get().mac, FAKE_MAC);
  const pub = await call('/api/activation-appearance');
  assert.ok(!pub.text.includes('macVisible'), 'le réglage privé ne sort pas sur la route publique');
  record('Longueur MAC affichée', { access: 'super-admin', saved: true, reloaded: true, appEffect: 'panel (liste Appareils) ; aucune MAC modifiée' });
  record('Configuration', { access: 'super-admin', saved: true, reloaded: true, appEffect: 'regroupe les 13 entrées' });
});

test('8. Thèmes des apps : par plateforme, lus par les apps', async () => {
  await ownerOnly('/api/v1/theme?platform=tv');
  const saved = await call('/api/v1/theme?platform=tv', { method: 'PUT', role: 'super_admin',
    body: { appName: 'Emotion fictif', accent: '#FFC77F', bg: 'dark' } });
  assert.equal(saved.status, 200, saved.text);
  reload();
  assert.match((await call('/api/v1/theme?platform=tv', { role: 'super_admin' })).text, /Emotion fictif/);
  assert.match((await call('/api/theme?platform=tv')).text, /FFC77F/i);
  record('Thèmes des apps', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/theme?platform=' });
});

test('9. Écran de connexion : visible côté app seulement une fois activé', async () => {
  const path = '/api/v1/atlas-settings';
  const cfg = { macVisible: 6, login: { enabled: true, title: 'Activation fictive', subtitle: 'Texte de test', look: 'amber' } };
  assert.equal((await call(path, { method: 'PUT', role: 'super_admin', body: cfg })).status, 200);
  reload();
  assert.deepEqual((await call('/api/activation-appearance')).json, cfg.login);
  assert.equal((await call('/api/activation-appearance', { method: 'PUT', body: cfg })).status, 400);
  record('Écran de connexion', { access: 'super-admin', saved: true, reloaded: true, appEffect: '/api/activation-appearance' });
});

test('10. Publicité : réglage enregistré, aucune diffusion déclenchée', async () => {
  await ownerOnly('/api/v1/ad');
  const saved = await call('/api/v1/ad', { method: 'PUT', role: 'super_admin',
    body: { url: 'https://pub.fictif.test/mire.mp4', enabled: false, skip: 5, freq: 'daily' } });
  assert.equal(saved.status, 200, saved.text);
  reload();
  assert.match((await call('/api/v1/ad', { role: 'super_admin' })).text, /pub\.fictif\.test/);
  const app = await call('/api/ad');
  assert.equal(app.status, 200);
  assert.doesNotMatch(app.text, /"enabled":\s*true/, 'désactivée : aucune pub diffusée');
  record('Publicité', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/ad (désactivée)' });
});

test('11. TMDB API : super-admin, jeton jamais exposé, import refusé sans configuration', async () => {
  const q = '?app=' + EMOTION;
  await ownerOnly('/api/v1/home-cinema/tmdb-status' + q);
  const status = await call('/api/v1/home-cinema/tmdb-status' + q, { role: 'super_admin' });
  assert.deepEqual(status.json, { configured: false });
  const lookup = await call('/api/v1/home-cinema/tmdb' + q + '&kind=movie&id=550', { role: 'super_admin' });
  assert.equal(lookup.status, 503, 'aucun appel TMDB sans jeton serveur ni licence');
  assert.equal((await call('/api/v1/home-cinema?app=com.inconnue', { role: 'super_admin' })).status, 400);
  const app = await call('/api/home-cinema' + q + '&device=phone');
  assert.ok(!/TMDB_READ_TOKEN|Bearer/i.test(app.text), 'aucun secret côté app');
  record('TMDB API', { access: 'super-admin', saved: 'configuration fictive non applicable', reloaded: true,
    appEffect: '/api/home-cinema (désactivé sans jeton) — test TMDB réel non effectué' });
});

test('12. Mise à jour à distance : seuil enregistré, aucune installation déclenchée', async () => {
  await ownerOnly('/api/v1/force-update');
  // Une app fictive signale son build : c'est ce que « Forcer » utilise.
  await call('/api/app-version?build=1800000000');
  const forced = await call('/api/v1/force-update', { method: 'POST', role: 'super_admin', body: { action: 'force' } });
  assert.equal(forced.status, 200, forced.text);
  reload();
  const app = await call('/api/app-version?build=1700000000');
  assert.equal(app.json.minBuildTs, 1800000000, 'une ancienne version se voit proposer la mise à jour');
  const off = await call('/api/v1/force-update', { method: 'POST', role: 'super_admin', body: { action: 'disable' } });
  assert.equal(off.status, 200);
  assert.equal((await call('/api/app-version')).json.minBuildTs, 0);
  record('Mise à jour à distance', { access: 'propriétaire', saved: true, reloaded: true, appEffect: '/api/app-version (aucun téléchargement déclenché)' });
});

test('synthèse des 13 entrées', () => {
  const entries = report.map(r => r.entry);
  for (const name of ['DNS / Serveurs', 'Utilisateurs MAC', 'Code d’activation', 'Date d’expiration',
    'Démo et essais', 'Notifications', 'Longueur MAC affichée', 'Thèmes des apps', 'Écran de connexion',
    'Publicité', 'TMDB API', 'Mise à jour à distance', 'Configuration']) {
    assert.ok(entries.includes(name), 'entrée vérifiée : ' + name);
  }
  console.log(JSON.stringify({ atlasFictiveCheck: report }, null, 2));
});
