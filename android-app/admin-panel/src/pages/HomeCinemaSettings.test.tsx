// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import { HomeCinemaSettings } from './HomeCinemaSettings';

it('prévisualise, réordonne puis enregistre les mêmes visuels', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const a = { image: 'https://images.example.com/a.webp', title: 'Premier film', details: '', rating: null };
  const b = { ...a, image: 'https://images.example.com/b.webp', title: 'Second film' };
  const original = { enabled: false, seconds: 8, slides: [a, b] };
  const fetcher = vi.fn(async (_url: string, init?: RequestInit) =>
    new Response(init?.method === 'PUT' ? String(init.body) : JSON.stringify(original), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const el = document.createElement('div');
  document.body.append(el);
  const root = createRoot(el);
  const btn = (label: string) => Array.from(el.querySelectorAll('button')).find(b => b.textContent === label)!;
  try {
    await act(async () => { root.render(<HomeCinemaSettings onLogout={() => {}} />); });
    expect(el.querySelector('img')?.src).toBe(a.image);
    await act(async () => { btn('Descendre').click(); });
    await act(async () => { el.querySelector('input[type=checkbox]')?.dispatchEvent(new MouseEvent('click', { bubbles: true })); });
    expect(el.querySelector('img')?.src).toBe(a.image);
    await act(async () => { el.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    const options = fetcher.mock.calls.find(([, opt]) => opt?.method === 'PUT')?.[1];
    expect(JSON.parse(String(options?.body))).toEqual({ ...original, enabled: true, slides: [b, a] });
    expect(el.textContent).toContain('Réglages enregistrés.');
  } finally {
    await act(async () => { root.unmount(); });
    el.remove();
    vi.unstubAllGlobals();
  }
});
