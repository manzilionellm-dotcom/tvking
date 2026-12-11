// =========================================================
//  Parcours navigateur des 13 entrées Atlas sur DONNÉES FICTIVES
// =========================================================
//  Le panel construit et le vrai Worker tournent en local
//  (cloudflare/preview_fictive_server.mjs). Les sessions sont des jetons
//  fictifs signés avec une clé inventée : aucun mot de passe, aucun compte,
//  aucune donnée de production. Les captures sont recopiées dans le journal
//  (même format que la revue Emotion) pour les relecteurs sans artefacts.
//
//  node admin-panel/e2e/atlas-fictive-tour.mjs http://127.0.0.1:4173 <dossier>
// =========================================================
import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { chromium } from 'playwright';
import { FICTIVE_MAC, fictiveToken } from '../../cloudflare/fictive_d1.mjs';

const [base, out] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const results = [];
const shots = [];

async function session(browser, role) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  await context.addInitScript(([token]) => {
    localStorage.setItem('auth_token', token);
    localStorage.setItem('panel_lang', 'fr');
  }, [fictiveToken(role)]);
  const page = await context.newPage();
  page.on('dialog', dialog => dialog.accept());
  return { context, page };
}

async function open(page, route) {
  await page.goto(base + route, { waitUntil: 'networkidle' });
  await page.waitForTimeout(400);
}

async function shot(page, name) {
  const file = join(out, name + '.png');
  await page.screenshot({ path: file, fullPage: false });
  shots.push(file);
}

function check(name, ok, detail = '') {
  results.push({ name, ok: Boolean(ok), detail });
  console.log(`${ok ? 'OK ' : 'ÉCHEC'} ${name}${detail ? ' — ' + detail : ''}`);
}

const browser = await chromium.launch();
try {
  // ---- Propriétaire (super-admin) : les 13 entrées ---------------------
  const owner = await session(browser, 'super_admin');
  const ownerHeaders = { Authorization: 'Bearer ' + fictiveToken('super_admin') };
  // Licence fictive pour que la page Activations ait une échéance à modifier.
  const activated = await owner.page.request.post(base + '/api/v1/activate', {
    headers: ownerHeaders, data: { mac: FICTIVE_MAC, plan: 'monthly', app_id: 'app_7motion' },
  });
  check('activation fictive préparée', activated.ok(), 'HTTP ' + activated.status());
  const pages = [
    ['01-dns-serveurs', '/servers'], ['02-utilisateurs-mac', '/devices'],
    ['03-code-activation', '/activate'], ['04-expiration', '/activations'],
    ['05-demo-tarifs', '/tarifs'], ['06-notifications', '/notifications'],
    ['08-themes', '/theme'], ['10-publicite', '/ad'], ['11-tmdb', '/tmdb'],
    ['12-mises-a-jour', '/force-update'], ['12b-applications', '/apps'],
    ['13-configuration', '/atlas-settings'],
  ];
  for (const [name, route] of pages) {
    await open(owner.page, route);
    const alert = await owner.page.locator('[role=alert]').allInnerTexts();
    check(`propriétaire ${route}`, owner.page.url().endsWith(route),
      alert.length ? 'message : ' + alert.join(' | ').slice(0, 160) : 'page chargée');
    await shot(owner.page, 'atlas-' + name);
  }

  // ---- Date d’expiration (4) : sauvegarde, relecture et effet côté app ---
  await open(owner.page, '/activations');
  await owner.page.getByRole('button', { name: 'Modifier la date' }).first().click();
  const target = await owner.page.evaluate(() => {
    const d = new Date(Date.now() + 40 * 86400000);
    d.setSeconds(0, 0);
    const p = n => String(n).padStart(2, '0');
    return { ms: d.getTime(), local: `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}` };
  });
  await owner.page.fill('#exact-expiry', target.local);
  await owner.page.getByRole('button', { name: 'Enregistrer l’échéance' }).click();
  await owner.page.getByText('Date d’expiration enregistrée.').waitFor({ timeout: 10000 });
  await shot(owner.page, 'atlas-04b-expiration-enregistree');
  await open(owner.page, '/activations');
  const licences = await (await owner.page.request.get(base + '/api/v1/licenses', { headers: ownerHeaders })).json();
  const licence = (licences.items || []).find(item => item.device_mac === FICTIVE_MAC);
  check('échéance relue après rechargement', licence && licence.expires_at === target.ms,
    licence ? new Date(licence.expires_at).toISOString() : 'licence absente');
  const status = await (await owner.page.request.get(base + '/api/status/' + FICTIVE_MAC)).json();
  check('effet côté app : /api/status paid_until', status.paid_until === target.ms, String(status.paid_until));

  // ---- Longueur MAC (7) + écran de connexion (9) : sauvegarde et relecture
  await open(owner.page, '/atlas-settings');
  await owner.page.selectOption('#mac-visible', '6');
  await owner.page.getByLabel('Activer la personnalisation').check();
  await owner.page.getByLabel('Titre personnalisé').fill('Activation fictive');
  await owner.page.getByLabel('Texte d’accueil').fill('Texte de test local');
  await owner.page.selectOption('#atlas-style', 'amber');
  await owner.page.getByRole('button', { name: 'Enregistrer la configuration' }).click();
  await owner.page.getByText('Réglages enregistrés.').waitFor({ timeout: 10000 });
  await owner.page.reload({ waitUntil: 'networkidle' });
  await owner.page.waitForTimeout(400);
  check('configuration relue après rechargement',
    (await owner.page.inputValue('#mac-visible')) === '6' &&
    (await owner.page.getByLabel('Titre personnalisé').inputValue()) === 'Activation fictive');
  await shot(owner.page, 'atlas-07-09-configuration-relue');
  const appearance = await (await owner.page.request.get(base + '/api/activation-appearance')).json();
  check('effet côté app : écran d’activation', appearance.enabled === true && appearance.title === 'Activation fictive',
    JSON.stringify(appearance));
  await open(owner.page, '/devices');
  const devicesText = await owner.page.locator('body').innerText();
  check('MAC affichée sur 6 caractères, fiche inchangée',
    devicesText.includes('••:00:00:A1') && !devicesText.includes(FICTIVE_MAC));
  await shot(owner.page, 'atlas-07-mac-courte-dans-appareils');
  await owner.context.close();

  // ---- Revendeur : entrées réservées masquées et refusées -------------------
  const reseller = await session(browser, 'reseller');
  await open(reseller.page, '/');
  const menu = await reseller.page.locator('nav').innerText().catch(() => '');
  check('revendeur : Configuration, TMDB et DNS absents du menu',
    !/Configuration Atlas|TMDB API|DNS \/ Serveurs/.test(menu));
  await shot(reseller.page, 'atlas-revendeur-menu');
  for (const route of ['/atlas-settings', '/tmdb']) {
    await open(reseller.page, route);
    check(`revendeur : ${route} redirigé`, !reseller.page.url().endsWith(route), reseller.page.url());
  }
  const forbidden = await reseller.page.request.get(base + '/api/v1/servers', {
    headers: { Authorization: 'Bearer ' + fictiveToken('reseller') },
  });
  check('revendeur : API DNS refusée', forbidden.status() === 403, 'HTTP ' + forbidden.status());
  await reseller.context.close();
} finally {
  await browser.close();
}

// Copie bornée des captures dans le journal (même format que la revue Emotion).
// Pas de process.exit() : sur un tube plein, les écritures restent en file et
// une sortie forcée tronquerait les captures. process.exitCode laisse tout vider.
const say = line => console.log(line);
writeFileSync(join(out, 'atlas-tour.json'), JSON.stringify(results, null, 2) + '\n');
for (const file of [...shots, join(out, 'atlas-tour.json')]) {
  const data = readFileSync(file);
  const name = file.split('/').pop();
  say(`EMOTION_EVIDENCE_BEGIN atlas/${name} ${data.length} ${createHash('sha256').update(data).digest('hex')}`);
  const encoded = data.toString('base64');
  for (let i = 0; i < encoded.length; i += 3000) say('EVB ' + encoded.slice(i, i + 3000));
  say(`EMOTION_EVIDENCE_END atlas/${name}`);
}
const failed = results.filter(r => !r.ok);
say(`Parcours Atlas : ${results.length - failed.length}/${results.length} contrôles réussis`);
process.exitCode = failed.length ? 1 : 0;
