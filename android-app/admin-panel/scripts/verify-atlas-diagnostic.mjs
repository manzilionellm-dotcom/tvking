// Intercepter toute requête du navigateur avant de charger le candidat.
import { readFile } from 'node:fs/promises';
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
const { chromium } = createRequire(import.meta.url)('playwright');
const source = await readFile(process.argv[2], 'utf8');
const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH, headless: true });
try {
  const panel = await browser.newContext({ serviceWorkers: 'block' });
  await panel.routeWebSocket('**/*', (ws) => ws.close());
  const page = await panel.newPage();
  const failures = [];
  let count = 0;
  page.on('pageerror', (e) => failures.push(e.name));
  page.setDefaultTimeout(5000);
  await panel.route('**/*', async (route) => {
    const req = route.request(),
      url = new URL(req.url());
    const headers = {
      'Access-Control-Allow-Origin': 'https://panel.fixture.test',
      'Access-Control-Allow-Credentials': 'true',
      'Access-Control-Allow-Methods': 'GET,POST,OPTIONS',
      'Access-Control-Allow-Headers': req.headers()['access-control-request-headers'] || '*',
    };
    if (req.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
    if (url.href === 'https://panel.fixture.test/blackbox')
      return route.fulfill({
        contentType: 'text/html',
        body: '<div id="root"></div><script type="module" src="/test.js"></script>',
      });
    if (url.href === 'https://panel.fixture.test/test.js')
      return route.fulfill({ contentType: 'application/javascript', body: source });
    if (url.pathname === '/api/v1/auth/me' || url.pathname === '/api/v1/me')
      return route.fulfill({
        headers,
        json: { user: { id: 'fixture', name: 'Test', role: 'super_admin', email: 'test@example.invalid' } },
      });
    if (url.pathname === '/api/v1/diagnostic') {
      count++;
      assert.equal(req.method(), 'POST');
      assert.deepEqual(req.postDataJSON(), { query: '0123456' });
      return route.fulfill({
        headers,
        json: {
          devices: [
            {
              mac: 'EM:00:00:00:00:01',
              app: 'Emotion TV',
              licenses: [],
              orders: [{ id: 'a', state: 'config_saved', kind: 'source', created: 1 }],
              findings: [{ topic: 'Lecture', start: 1, end: 2, n: 0, cause: 'DONNÉES INSUFFISANTES' }],
            },
          ],
        },
      });
    }
    return route.fulfill({ status: 404, headers, json: { error: 'fixture' } });
  });
  await page.addInitScript(() => localStorage.setItem('auth_token', 'fixture'));
  await page.goto('https://panel.fixture.test/blackbox');
  await page.getByText('Diagnostic ATLAS AI', { exact: true }).click();
  assert.equal(count, 0);
  await page.getByLabel(/Code, MAC/).fill('0123456');
  await page.getByRole('button', { name: 'Analyser' }).click();
  await page.getByText(/DONNÉES INSUFFISANTES/).waitFor();
  await page.getByText('Listes, opérations et incidents', { exact: true }).click();
  await page.getByText(/CONFIGURATION ENREGISTRÉE · IMPORT NON CONFIRMÉ/).waitFor();
  assert.equal(count, 1);
  assert.deepEqual(failures, []);
  console.log('Chromium • recherche, fiche et seuils vérifiés');
} finally {
  await browser.close();
}
