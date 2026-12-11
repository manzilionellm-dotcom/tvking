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
  const fetcher = vi.fn(async (url: string, init?: RequestInit) =>
    new Response(init?.method === 'PUT' ? String(init.body) : JSON.stringify(
      url.endsWith('/tmdb-status') ? { configured: false } : original
    ), { status: 200 }));
  vi.stubGlobal('fetch', fetcher);
  const el = document.createElement('div');
  document.body.append(el);
  const root = createRoot(el);
  const btn = (label: string) => Array.from(el.querySelectorAll('button')).find(b => b.textContent === label)!;
  try {
    await act(async () => { root.render(<HomeCinemaSettings onLogout={() => {}} />); });
    expect(el.querySelector('img')?.src).toBe(a.image);
    expect(btn('Importer').disabled).toBe(true);
    expect(el.textContent).toContain('Import TMDB désactivé sur ce serveur.');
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

it('importe un fond TMDB dans l’aperçu sans publier le carrousel', async () => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  const image = 'https://image.tmdb.org/t/p/w780/demo.jpg';
  const fetcher = vi.fn(async (url: string, _init?: RequestInit) => Response.json(
    url.endsWith('/tmdb-status') ? { configured: true }
      : url.includes('/tmdb?') ? { title: 'Film de test', details: 'TMDB', image, rating: null }
      : { enabled: false, seconds: 8, slides: [] },
  ));
  vi.stubGlobal('fetch', fetcher);
  const el = document.createElement('div');
  document.body.append(el);
  const root = createRoot(el);
  try {
    await act(async () => { root.render(<HomeCinemaSettings onLogout={() => {}} />); });
    const input = el.querySelector<HTMLInputElement>('input[inputmode=numeric]')!;
    const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!;
    await act(async () => {
      setValue.call(input, '100');
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    const importer = [...el.querySelectorAll('button')].find(x => x.textContent === 'Importer')!;
    expect(importer.disabled).toBe(false);
    await act(async () => { importer.click(); });
    expect(el.querySelector('img')?.src).toBe(image);
    expect(fetcher.mock.calls.some(([url]) => url.endsWith('/tmdb?id=100&kind=movie'))).toBe(true);
    expect(fetcher.mock.calls.some(([, init]) => init?.method === 'PUT')).toBe(false);
  } finally {
    await act(async () => { root.unmount(); });
    el.remove();
    vi.unstubAllGlobals();
  }
});
