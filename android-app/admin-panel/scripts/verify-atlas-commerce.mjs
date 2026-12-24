// Tests du JavaScript dans Chromium avec un contexte vierge et un réseau simulé.
// Lancer avec Playwright disponible et CHROMIUM_PATH si Chromium est installé séparément.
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
  page.setDefaultTimeout(4000);
  const base = 'https://panel.fixture.test';
  const user = { id:'test', email:'user@example.test', name:'Test', role:'super_admin' };
  const payments = { available:true, confirmed:1, unresolved:0, unmatched_orders:0,
    by_currency:[{ currency:'EUR', count:1, cents:234 }] };
  const mock = {
    '/api/v1/auth/me': { user }, '/api/v1/me': { user },
    '/api/v1/stats/overview': { revenue_30d_cents:0, payments_30d:payments, expiring_7d:204 },
    '/api/v1/insights': { unavailable:[], health: { watching:0,bad:0,quality:null,byChannel:[],byVersion:[],byCountry:[] },
      money: { payments30:payments, expiring7d:204, trialsExpiring7d:5, nonTrialActive:8, nonTrialExpired:2,
        nonTrialCreated30:2, perDay:[], byPlan:[], byReseller:[], expiring:[], lost:[] }, fraud:{sameBox:[]} },
    '/api/v1/licenses': { items:[{id:'lic',status:'inactive',plan:'custom',expires_at:null}] },
  };
  await panel.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url());
    const headers = { 'Access-Control-Allow-Origin':base, 'Access-Control-Allow-Methods':'GET,OPTIONS',
      'Access-Control-Allow-Headers':'*' };
    if (req.method() === 'OPTIONS') return route.fulfill({ status:204, headers });
    if (url.origin === base && req.resourceType() === 'document') {
      return route.fulfill({ contentType:'text/html', body:'<div id="root"></div><script type="module" src="/test.js"></script>' });
    }
    if (url.href===base+'/test.js') return route.fulfill({contentType:'application/javascript',body:source});
    if (req.method()==='GET' && mock[url.pathname]) return route.fulfill({headers,json:mock[url.pathname]});
    return route.fulfill({status:404,headers,json:{error:'fixture'}});
  });
  await page.addInitScript(() => localStorage.setItem('auth_token','fixture'));
  await page.goto(base+'/');
  await page.getByText('2,34').waitFor();
  await page.goto(base+'/insights');
  await page.getByText('Actives hors essai').waitFor();
  await page.getByText('204',{exact:true}).waitFor();
  await page.goto(base+'/activations');
  await page.getByText('Inactive',{exact:true}).waitFor();
  assert.equal(await page.getByText('À vie',{exact:true}).count(),0);
  assert.deepEqual(failures,[]);
  console.log('PASS Chromium · paiements, licences, échéances et accès inactif');
} finally { await browser.close(); }
