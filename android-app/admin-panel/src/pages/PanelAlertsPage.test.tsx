// @vitest-environment jsdom
import { act, type ReactNode } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { PanelAlertsPage } from './PanelAlertsPage';

const account = vi.hoisted(() => ({ role: 'super_admin', id: 'fixture' }));
vi.mock('@/lib/api', async (original) => ({ ...await original<typeof import('@/lib/api')>(), getCurrentUser: () => account }));
vi.mock('@/components/AppLayout', () => ({ AppLayout: ({ children }: { children: ReactNode }) => <main>{children}</main> }));
(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement, root: Root;
const network = vi.fn();
const raw = { v: 1, type: 'problem', seq: 100, event_id: 'pae_test_100', title: 'Vérification',
  created_at: 1700000000000, read_at: null, message: 'Détection', url: '/devices?mac=MK:11:22:33:44:55' };
const summary = { ok: true, view: 'incidents', next_cursor: 100, unread_count: 100, unread_incidents: 1,
  items: [{ ...raw, occurrences: 100, priority: 'P1', scope: 'collective', recent_devices: 3 }], next_before: 100 };
const queue = (...pages: unknown[]) => pages.forEach(page => network.mockResolvedValueOnce(Response.json(page)));
const text = () => host.textContent;
const click = async (label: string) => {
  const button = [...host.querySelectorAll('button')].find(el => el.textContent === label);
  expect(button).toBeTruthy();
  await act(async () => button!.click());
};
const mount = async () => act(async () => root.render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
  <PanelAlertsPage onLogout={() => {}} /></MemoryRouter>));
beforeEach(() => {
  account.role = 'super_admin';
  vi.stubGlobal('fetch', network.mockReset());
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });

it('affiche un dossier, le nombre réel et la corrélation, historique et pages sur le même instantané', async () => {
  queue(summary, { ok: true, view: 'history', items: [raw], next_before: null }, summary, { ...summary, items: [] });
  await mount();
  expect(network.mock.calls[0][0]).toContain('view=incidents');
  expect(host.querySelectorAll('article')).toHaveLength(1);
  expect(text()).toContain('1 dossier non lu · 100 alertes non lues');
  expect(text()).toContain('P1 · Vérification · 100 occurrences');
  expect(text()).toContain('3 appareils en dix minutes');
  await click('Historique');
  expect(text()).toContain('Historique du dossier');
  expect(network.mock.calls[1][0]).toContain('view=history&incident=pae_test_100');
  await click('Retour');
  await click('Plus anciennes');
  expect(network.mock.calls[3][0]).toContain('before=100&through=100');
});

it('ne traite pas un échec comme une lecture et lie la demande à la dernière occurrence affichée', async () => {
  queue(summary);
  network.mockRejectedValueOnce(new Error('fixture'));
  await mount();
  await click('Marquer le dossier comme lu');
  expect(JSON.parse(network.mock.calls[1][1].body)).toEqual({incident:raw.event_id});
  expect(host.querySelector('[role=alert]')).toBeTruthy();
  expect(text()).toContain('100 alertes non lues');
  queue({ok:true,updated:100},{...summary, unread_count:0, unread_incidents:0, items:[{...summary.items[0],read_at:1}]});
  await click('Marquer le dossier comme lu');
  expect(text()).toContain('0 alertes non lues');
  expect(text()).not.toContain('Marquer le dossier comme lu');
});

it('le mode brut reste compatible avec un Worker historique', async () => {
  queue({ok:true,items:[raw],unread_count:1,next_cursor:100},{ok:true,updated:1},{ok:true,items:[],unread_count:0,next_cursor:100});
  await mount();
  await click('Marquer comme lue');
  expect(JSON.parse(network.mock.calls[1][1].body)).toEqual({event_ids:[raw.event_id]});
  expect(network.mock.calls[2][0]).toContain('after=100');
  expect(text()).toContain('0 alertes non lues');
});

it('ne charge aucune alerte pour un revendeur', async () => {
  account.role = 'reseller';
  await mount();
  expect(network).not.toHaveBeenCalled();
});
