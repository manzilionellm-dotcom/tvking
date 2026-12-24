// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, expect, it, vi } from 'vitest';
import { setCurrentUser, type MeUser } from '@/lib/api';
import { Diagnostic } from './Diagnostic';

const host = document.createElement('div');
document.body.appendChild(host);
(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => {
  vi.unstubAllGlobals();
  setCurrentUser(null);
});
it('aucun contrôle ni chargement pour le revendeur', async () => {
  setCurrentUser({ role: 'reseller' } as MeUser);
  const root = createRoot(host);
  await act(async () => root.render(<Diagnostic onLogout={() => {}} />));
  expect(host.innerHTML).toBe('');
  await act(async () => root.unmount());
});
it('lecture explicite par POST, réponse vide, effacement à la fermeture', async () => {
  setCurrentUser({ role: 'super_admin' } as MeUser);
  const root = createRoot(host);
  const fetcher = vi.fn().mockResolvedValue(
    Response.json({
      devices: [],
      findings: [
        {
          topic: 'Pays',
          cause: 'DONNÉES INSUFFISANTES',
          n: 0,
          start: 1,
          end: 2,
        },
      ],
    }),
  );
  vi.stubGlobal('fetch', fetcher);
  await act(async () => root.render(<Diagnostic onLogout={() => {}} />));
  expect(fetcher).not.toHaveBeenCalled();
  const field = host.querySelector('input')!;
  field.value = '0123456';
  await act(async () => {
    host.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  });
  expect(fetcher.mock.calls[0][0]).toBe('/api/v1/diagnostic');
  expect(fetcher.mock.calls[0][1].body).toBe(JSON.stringify({ query: '0123456' }));
  expect(field.value).toBe('');
  expect(host.textContent).toContain('DONNÉES INSUFFISANTES');
  await act(async () => {
    host.querySelector('details')!.dispatchEvent(new Event('toggle'));
  });
  expect(host.textContent).not.toContain('DONNÉES INSUFFISANTES');
  await act(async () => root.unmount());
});
