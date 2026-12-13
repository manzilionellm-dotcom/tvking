// @vitest-environment jsdom
// Composant et client HTTP réels. Seuls le réseau et le presse-papiers
// sont simulés, sans requête vers une installation ou une liste réelle.
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCurrentUser, setToken } from '@/lib/api';
import { NovatubePairing } from './NovatubePairing';

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const link = 'https://test.invalid/get.php?username=test&password=fixture';
const receipt = { ok: true, activated: true, source_rev: 1 };
let host: HTMLDivElement;
let root: Root;
const logout = vi.fn();
const request = vi.fn();
const text = () => host.textContent || '';
const input = (id: string) => host.querySelector<HTMLInputElement>('#pair-' + id)!;
const submit = () => host.querySelector<HTMLButtonElement>('button[type=submit]')!;
function click(label: string) {
  const button = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.includes(label))!;
  return act(async () => { button.click(); });
}
async function enter(id: string, value: string) {
  await act(async () => {
    const field = input(id);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(field, value);
    field.dispatchEvent(new Event('input', { bubbles: true }));
  });
}
async function mount(role = 'super_admin') {
  setCurrentUser({ role, id: 'test', name: 'Test', email: 'test@example.invalid' });
  await act(async () => root.render(
    <NovatubePairing onLogout={logout} disabled={false}><div>Activation MAC</div></NovatubePairing>
  ));
}
async function open() {
  await mount();
  await click('Activer NovaTube');
  expect(text()).not.toContain('Activation MAC');
  await enter('code', '001 230');
  await enter('url', link);
}

beforeEach(() => {
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
  setToken('test-token');
  vi.stubGlobal('fetch', request);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  setCurrentUser(null);
  setToken(null);
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

describe('Premier envoi NovaTube', () => {
  it.each(['reseller', 'admin', 'support'])('préserve le formulaire MAC seul pour %s', async role => {
    await mount(role);
    expect(text()).toBe('Activation MAC');
    expect(request).not.toHaveBeenCalled();
  });

  it('copie les six chiffres, conserve les zéros et envoie un POST unique sans changer la licence', async () => {
    const copy = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText: copy } });
    await open();
    expect(input('url').type).toBe('password');
    await click('Copier');
    expect(copy).toHaveBeenCalledWith('001230');
    await enter('label', ' Salon ');
    let resolve!: (response: Response) => void;
    request.mockImplementationOnce(() => new Promise<Response>(done => { resolve = done; }));
    await act(async () => { submit().click(); submit().click(); });
    expect(request).toHaveBeenCalledTimes(1);
    expect(submit().disabled).toBe(true);
    const [url, options] = request.mock.calls[0];
    expect(url).toMatch(/\/api\/v1\/novatube4k\/pairing\/activate$/);
    expect(options.method).toBe('POST');
    expect(options.headers.Authorization).toBe('Bearer test-token');
    expect(JSON.parse(options.body)).toEqual({ code: '001230', m3u_url: link, label: 'Salon' });
    await act(async () => resolve(Response.json(receipt)));
    expect(text()).toContain('Liste enregistrée');
    expect(text()).not.toContain(link);
    expect(JSON.stringify(localStorage)).not.toContain('001230');
    expect(JSON.stringify(localStorage)).not.toContain(link);
    await click('Activer un autre');
    expect(input('url').value).toBe('');
    expect(input('code').value).toBe('');
    await click('Retour');
    expect(text()).toContain('Activation MAC');
  });

  it('bloque un code tronqué, un lien invalide et des identifiants avant le serveur', async () => {
    await open();
    for (const bad of ['00123', '1234567', '00123X', '-123456']) {
      await enter('code', bad);
      expect(submit().disabled).toBe(true);
    }
    await enter('code', '654321');
    for (const bad of ['', 'file:///test', 'https://test:pass@test.invalid/test']) {
      await enter('url', bad);
      expect(submit().disabled).toBe(true);
    }
    expect(request).not.toHaveBeenCalled();
  });

  it.each([
    [404, 'Code invalide'], [409, 'déjà configuré'], [422, 'inactive'], [429, 'Trop de tentatives'],
    [403, 'propriétaire'], [503, 'indisponible'], [200, 'non confirmé'],
  ] as const)('traite la réponse %s sans afficher de données sensibles', async (status, message) => {
    await open();
    request.mockResolvedValueOnce(Response.json({ ok: true, activated: true, message: link }, { status }));
    await click('Activer la liste');
    expect(text()).toContain(message);
    expect(text()).not.toContain(link);
    expect(text()).not.toContain('Liste enregistrée');
  });
});
