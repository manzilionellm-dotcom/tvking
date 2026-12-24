// @vitest-environment jsdom
import { act, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { DashboardPage } from './DashboardPage';
import { InsightsPage } from './InsightsPage';
import { ActivationsPage } from './ActivationsPage';

const mocks = vi.hoisted(() => ({ overview: vi.fn(), get: vi.fn(), list: vi.fn() }));
vi.mock('@/lib/api', async importOriginal => ({
  ...await importOriginal<typeof import('@/lib/api')>(),
  statsApi: { overview: mocks.overview }, insightsApi: { get: mocks.get },
  licensesApi: { list: mocks.list }, getCurrentUser: () => ({role: 'super_admin'}),
}));
vi.mock('@/components/AppLayout', () => ({
  AppLayout: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
let root: ReturnType<typeof createRoot>;
async function render(page: ReactNode) {
  const host = document.createElement('div');
  root = createRoot(host);
  await act(async () => { root.render(<MemoryRouter>{page}</MemoryRouter>); });
  return host.textContent || '';
}
afterEach(async () => { await act(async () => root?.unmount()); });

it('ne transforme pas un ancien agrégat sans devise en recette certaine', async () => {
  mocks.overview.mockResolvedValue({ revenue_30d_cents: 301 });
  expect(await render(<DashboardPage onLogout={vi.fn()} />)).not.toContain('3,01');
});

it('sépare les devises confirmées sans reprendre le total historique', async () => {
  mocks.overview.mockResolvedValue({ revenue_30d_cents: 301, payments_30d: {
    available: true, confirmed: 2, unresolved: 0, unmatched_orders: 0,
    by_currency: [{currency:'EUR',count:1,cents:100},{currency:'USD',count:1,cents:201}],
  } });
  const text = await render(<DashboardPage onLogout={vi.fn()} />);
  expect(text).toContain('1,00');
  expect(text).toContain('2,01');
  expect(text).not.toContain('3,01');
});

it('montre le vrai total au-delà de la page, sans qualifier une licence de vente', async () => {
  mocks.get.mockResolvedValue({ unavailable: [], health: {
    watching:0, bad:0, quality:null, byChannel:[], byCountry:[], byVersion:[{key:'111',count:1,quality:90}],
  }, money: { nonTrialActive:8, nonTrialExpired:2, nonTrialCreated30:2, expiring7d:204,
    trialsExpiring7d:3, activeTrials:4, paidActive:1, paidExpired:1, newPaid30:1,
    byPlan:[], byReseller:[], perDay:[], expiring:[], lost:[], resellerActivations30:0, resellerRenewals30:1,
  }, fraud: {sameBox:[]} });
  const text = await render(<InsightsPage onLogout={vi.fn()} />);
  expect(text).toContain('204');
  expect(text).toContain('hors essai');
  expect(text).not.toMatch(/payants actifs|Ils ont payé|ZUNO v111/);
});

it('une inscription inactive sans échéance ne devient pas une licence à vie', async () => {
  mocks.list.mockResolvedValue({ items: [{ id:'d', status:'inactive', plan:'custom', expires_at:null }] });
  const text = await render(<ActivationsPage onLogout={vi.fn()} />);
  expect(text).not.toContain('À vie');
  expect(text).toContain('Inactive');
});
