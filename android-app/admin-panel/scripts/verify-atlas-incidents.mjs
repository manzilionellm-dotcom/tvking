// Exécute le candidat JS dans Chromium avec toutes les requêtes interceptées.
// Le profil et les alertes sont fictifs, aucune connexion à Atlas.
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const { chromium } = createRequire(import.meta.url)('playwright');
const source = await readFile(process.argv[2], 'utf8');
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, headless: true });
try {
  const panel = await browser.newContext({ serviceWorkers: 'block' });
  await panel.routeWebSocket('**/*', ws => ws.close());
  const page = await panel.newPage();
  const failures = [];
  page.on('pageerror', e => failures.push(e.name));
  page.setDefaultTimeout(5000);
  const event = { v: 1, type: 'problem', seq: 100, event_id: 'pae_test_100', title: 'Vérification',
    created_at: Date.now(), message: 'Détection', url: '/devices?mac=MK:11:22:33:44:55' };
  let read = false;
  await panel.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    const headers = { 'Access-Control-Allow-Origin': 'https://panel.fixture.test',
      'Access-Control-Allow-Methods': 'GET,POST,OPTIONS', 'Access-Control-Allow-Headers': '*' };
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
    if (url.href === 'https://panel.fixture.test/alerts') {
      return route.fulfill({ contentType: 'text/html', body: '<div id="root"></div><script type="module" src="/test.js"></script>' });
    }
    if (url.href === 'https://panel.fixture.test/test.js') return route.fulfill({ contentType: 'application/javascript', body: source });
    if (url.pathname === '/api/v1/auth/me' || url.pathname === '/api/v1/me') {
      return route.fulfill({ headers, json: { user: { id: 'fixture', name: 'Test', role: 'super_admin', email: 'test@example.invalid' } } });
    }
    if (url.pathname === '/api/v1/panel-alerts/read') {
      read = req.postDataJSON().incident === event.event_id;
      return route.fulfill({ headers, json: { ok: read, updated: read ? 100 : 0 } });
    }
    if (url.pathname === '/api/v1/panel-alerts/events') {
      const view = url.searchParams.get('view');
      const current = { ...event, read_at: read ? Date.now() : null };
      if (view === 'history') return route.fulfill({ headers, json: { ok: true, view, items: [current], next_before: null } });
      return route.fulfill({ headers, json: { ok: true, view, next_cursor: 100, next_before: null,
        unread_count: read ? 0 : 100, unread_incidents: read ? 0 : 1,
        items: [{ ...current, occurrences: 100, priority: 'P1', scope: 'individual', recent_devices: 1 }] } });
    }
    return route.fulfill({ status: 404, headers, json: { error: 'fixture' } });
  });
  await page.addInitScript(() => localStorage.setItem('auth_token', 'fixture'));
  await page.goto('https://panel.fixture.test/alerts');
  await page.getByText('P1 · Vérification · 100 occurrences').waitFor();
  await page.getByRole('button', { name: 'Historique' }).click();
  await page.getByText('Historique du dossier').waitFor();
  await page.getByRole('button', { name: 'Retour', exact: true }).click();
  await page.getByRole('button', { name: 'Marquer le dossier comme lu' }).click();
  await page.getByText('0 dossiers non lus · 0 alertes non lues').waitFor();
  assert.equal(read, true);
  assert.deepEqual(failures, []);
  console.log('PASS Chromium · synthèse, historique, retour, lecture confirmée');
} finally { await browser.close(); }
