// @vitest-environment jsdom
import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CmsBoard } from './CmsBoard';
import { MAX_BYTES, type Snapshot } from '../lib/cms8k';

const fixture: Snapshot = {
  format: 'atlas-cms-v1', date: '2032-03-10', credits: 21,
  lines: [
    { ref: 'L101', system: 'M3U', end: 'AB12', created: '2032-03-10', expires: '2032-03-11', status: 'soon', online: true, event: 'Demo' },
    { ref: 'L102', system: 'MAG', end: 'XY34', created: '2032-01-01', expires: '2032-03-17', status: 'active', online: false, event: 'Renew' },
    { ref: 'L103', system: 'E2', end: 'ZZ56', created: '2032-03-01', expires: '2032-03-09', status: 'expired', online: false, event: 'Demo' },
  ],
  bouquets: ['Cinéma fictif', 'Famille fictive'],
  operations: [{ date: '2032-03-10', event: 'Demo', system: 'M3U', cost: 0 }],
};
const contact = { id: 'test-client-a', label: 'Élodie Exemple', hint: '91' };
let host: HTMLDivElement;
let root: Root;
const copy = vi.fn(async (_text: string) => {});
const request = vi.fn();
const popup = vi.fn();

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('fetch', request);
  vi.stubGlobal('open', popup);
  vi.spyOn(XMLHttpRequest.prototype, 'send').mockImplementation(() => { throw new Error('Réseau interdit'); });
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: copy } });
  // jsdom ne met pas en œuvre la gestion native des dialogues.
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) { this.open = true; },
    close(this: HTMLDialogElement) { this.open = false; },
  });
  host = document.createElement('div');
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  expect(request).not.toHaveBeenCalled();
  expect(popup).not.toHaveBeenCalled();
  expect(XMLHttpRequest.prototype.send).not.toHaveBeenCalled();
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal');
  Reflect.deleteProperty(HTMLDialogElement.prototype, 'close');
  Reflect.deleteProperty(navigator, 'clipboard');
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

function el<T extends HTMLElement = HTMLElement>(selector: string) {
  const match = host.querySelector<T>(selector);
  if (!match) throw new Error('Élément absent : ' + selector);
  return match;
}
function button(text: string) {
  const match = Array.from(host.querySelectorAll('button')).find(b =>
    b.getAttribute('aria-label') === text || b.textContent?.trim() === text);
  if (!match) throw new Error('Bouton absent : ' + text);
  return match;
}
function click(text: string) { act(() => button(text).click()); }
function input(selector: string, value: string) {
  const field = el<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>(selector);
  act(() => {
    Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), 'value')!.set!.call(field, value);
    field.dispatchEvent(new Event(field instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
  });
}
function refs() {
  return Array.from(host.querySelectorAll('[aria-label^="Détails "]'), b => b.getAttribute('aria-label')!.slice(8));
}
async function upload(data: unknown, size?: number) {
  const raw = JSON.stringify(data);
  const file = new File([raw], 'releve.json', { type: 'application/json' });
  const read = vi.fn(async () => raw);
  Object.defineProperty(file, 'text', { value: read });
  if (size !== undefined) Object.defineProperty(file, 'size', { value: size });
  const field = el<HTMLInputElement>('input[type=file]');
  Object.defineProperty(field, 'files', { configurable: true, value: [file] });
  await act(async () => { field.dispatchEvent(new Event('change', { bubbles: true })); });
  return read;
}

describe('CMS-8K dans Atlas', () => {
  it('importe un fichier privé, inclut J+7 et filtre les références sans contacter Atlas', async () => {
    const lookup = vi.fn();
    act(() => root.render(<CmsBoard lookup={lookup} />));
    expect(host.textContent).toContain('Ouvrir un relevé privé');
    await upload(fixture);
    expect(host.querySelector('[role=alert]')).toBeNull();
    expect(refs()).toEqual(['L101', 'L102']);
    expect(host.textContent).toContain('2 à traiter');
    click('Voir toutes les échéances');
    input('[aria-label="Rechercher"]', 'xy34');
    expect(refs()).toEqual(['L102']);
    input('[aria-label="Rechercher"]', '');
    input('[aria-label="État"]', 'Essais actifs');
    expect(refs()).toEqual(['L101']);
    input('[aria-label="Système"]', 'E2');
    expect(refs()).toEqual([]);
    expect(lookup).not.toHaveBeenCalled();
  });

  it('refuse les champs secrets, liens et fichiers trop grands sans perdre le relevé courant', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
    act(() => root.render(<CmsBoard initial={fixture} />));
    for (const invalid of [
      { ...fixture, api_key: 'secret-fictif' },
      { ...fixture, lines: [{ ...fixture.lines[0], password: 'secret-fictif' }] },
      { ...fixture, bouquets: ['https://example.invalid/liste?password=secret-fictif'] },
    ]) {
      await upload(invalid);
      expect(el('[role=alert]').textContent).toContain('Import refusé');
      expect(host.textContent).not.toContain('secret-fictif');
      expect(refs()).toEqual(['L101', 'L102']);
    }
    const read = await upload(fixture, MAX_BYTES + 1);
    expect(read).not.toHaveBeenCalled();
    expect(confirm).not.toHaveBeenCalled();
  });

  it('prépare un essai, permet sa traduction et sa copie modifiée sans envoi', async () => {
    act(() => root.render(<CmsBoard initial={fixture} />));
    click('Détails L101');
    expect(el<HTMLTextAreaElement>('dialog textarea').value).toContain('essai');
    input('dialog select', 'en');
    expect(el<HTMLTextAreaElement>('dialog textarea').value).toContain('trial');
    expect(copy).not.toHaveBeenCalled();
    input('dialog textarea', 'Brouillon fictif');
    await act(async () => button('Copier').click());
    expect(copy).toHaveBeenCalledTimes(1);
    expect(copy).toHaveBeenCalledWith('Brouillon fictif');
    expect(host.textContent).toContain('Aucun envoi');
    expect(host.querySelector('form, a[href*="wa.me"], a[href*="whatsapp"]')).toBeNull();
    click('Fermer');
    click('Détails L102');
    expect(el<HTMLTextAreaElement>('dialog textarea').value).toContain('renouveler');
  });

  it('associe uniquement la fiche choisie, mémorise le bouquet et le suivi jusqu’au remplacement confirmé', async () => {
    const lookup = vi.fn(async (_q: string, _signal: AbortSignal) =>
      [contact, { id: 'test-client-b', label: 'Autre Exemple', hint: '17' }]);
    act(() => root.render(<CmsBoard initial={fixture} lookup={lookup} />));
    click('Détails L101');
    click('Client et bouquet');
    input('dialog input[type=search]', 'E');
    expect(button('Chercher dans Atlas').disabled).toBe(true);
    input('dialog input[type=search]', '  Elodie  ');
    expect(lookup).not.toHaveBeenCalled();
    await act(async () => button('Chercher dans Atlas').click());
    expect(lookup).toHaveBeenCalledTimes(1);
    expect(lookup).toHaveBeenCalledWith('Elodie', expect.any(AbortSignal));
    expect(button('Détails L101').textContent).not.toContain('Exemple');
    click('Élodie Exemple · ••91');
    expect(button('Détails L101').textContent).toContain(contact.label);
    expect(button('Détails L102').textContent).not.toContain(contact.label);
    input('dialog select', 'ZUNO');
    input('dialog label + label select', 'Cinéma fictif');
    act(() => el<HTMLInputElement>('dialog input[type=checkbox]').click());
    click('Fermer');
    expect(host.textContent).toContain('1 à traiter');
    click('Voir toutes les échéances');
    input('[aria-label="État"]', 'Traitées');
    for (const term of ['elodie', 'zuno', 'cinema']) {
      input('[aria-label="Rechercher"]', term);
      expect(refs()).toEqual(['L101']);
    }
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    await upload(fixture);
    expect(button('Détails L101').textContent).toContain(contact.label);
    await upload(fixture);
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(host.textContent).not.toContain(contact.label);
    expect(host.textContent).toContain('2 à traiter');
    expect(lookup).toHaveBeenCalledTimes(1);
  });

  it('exporte uniquement le relevé sans la fiche associée ni le marquage de session', async () => {
    const lookup = vi.fn(async () => [contact]);
    act(() => root.render(<CmsBoard initial={fixture} lookup={lookup} />));
    click('Détails L101');
    click('Client et bouquet');
    input('dialog input[type=search]', 'Elodie');
    await act(async () => button('Chercher dans Atlas').click());
    click('Élodie Exemple · ••91');
    act(() => el<HTMLInputElement>('dialog input[type=checkbox]').click());
    click('Fermer');
    expect(host.textContent).toContain('1 à traiter');
    expect(refs()).toEqual(['L102']);
    click('Voir toutes les échéances');
    expect(button('Détails L101').textContent).toContain(contact.label);

    const download = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    const create = vi.fn((_source: Blob | MediaSource) => 'blob:local-test');
    const revoke = vi.fn();
    vi.stubGlobal('URL', class extends URL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    });
    vi.useFakeTimers();
    try {
      click('Exporter JSON');
      expect(download).toHaveBeenCalledTimes(1);
      expect(create).toHaveBeenCalledTimes(1);
      vi.runOnlyPendingTimers();
      expect(revoke).toHaveBeenCalledWith('blob:local-test');
    } finally { vi.useRealTimers(); }
    const reader = new FileReader();
    const exported = await new Promise<string>((resolve, reject) => {
      reader.onload = () => resolve(String(reader.result));
      reader.onerror = () => reject(reader.error);
      reader.readAsText(create.mock.calls[0][0] as Blob);
    });
    expect(JSON.parse(exported)).toEqual(fixture);
  });

  it('écarte les réponses tardives après modification de la recherche ou fermeture', async () => {
    let finish!: (value: typeof contact[]) => void;
    const lookup = vi.fn((_q: string, _signal: AbortSignal) =>
      new Promise<typeof contact[]>(resolve => { finish = resolve; }));
    act(() => root.render(<CmsBoard initial={fixture} lookup={lookup} />));
    click('Détails L101');
    click('Client et bouquet');
    input('dialog input[type=search]', 'Elodie');
    click('Chercher dans Atlas');
    input('dialog input[type=search]', 'Autre');
    expect(lookup.mock.calls[0][1].aborted).toBe(true);
    await act(async () => finish([contact]));
    expect(host.textContent).not.toContain(contact.label);
    click('Chercher dans Atlas');
    click('Fermer');
    expect(lookup.mock.calls[1][1].aborted).toBe(true);
    await act(async () => finish([contact]));
    expect(host.textContent).not.toContain(contact.label);
  });
});

describe('Relances et historique CMS-8K', () => {
  it('fait remonter la neuvième échéance et conserve le statut CMS dans toutes les lignes', () => {
    const lines = Array.from({length: 9}, (_, i) => ({...fixture.lines[0], ref: 'L10' + (i + 1)}));
    act(() => root.render(<CmsBoard initial={{...fixture, lines}} />));
    expect(refs()).toHaveLength(8);
    expect(refs()).not.toContain('L109');
    for (const {ref} of lines.slice(0, 8)) {
      click('Détails ' + ref);
      act(() => el<HTMLInputElement>('dialog input[type=checkbox]').click());
      click('Fermer');
    }
    expect(refs()).toEqual(['L109']);
    click('1 à traiter');
    expect(el<HTMLSelectElement>('[aria-label="État"]').value).toBe('À traiter');
    expect(refs()).toEqual(['L109']);
    input('[aria-label="État"]', 'Traitées');
    expect(refs()).toHaveLength(8);
    expect(button('Détails L101').textContent).toContain('Fin proche');
    expect(button('Détails L101').textContent).toContain('Traitée');
    click('Détails L101');
    act(() => el<HTMLInputElement>('dialog input[type=checkbox]').click());
    click('Fermer');
    click('Vue d’ensemble');
    expect(refs()).toEqual(['L101', 'L109']);
  });

  it('avertit avant un rechargement si le suivi a changé et ne garde rien après démontage', () => {
    const leave = () => window.dispatchEvent(new Event('beforeunload', {cancelable: true}));
    act(() => root.render(<CmsBoard initial={fixture} />));
    expect(leave()).toBe(true);
    click('Détails L101');
    act(() => el<HTMLInputElement>('dialog input[type=checkbox]').click());
    click('Fermer');
    expect(leave()).toBe(false);
    act(() => root.render(null));
    expect(leave()).toBe(true);
    act(() => root.render(<CmsBoard initial={fixture} />));
    expect(leave()).toBe(true);
    expect(host.textContent).toContain('2 à traiter');
    expect(refs()).toEqual(['L101', 'L102']);
  });

  it('signale un relevé ancien même si une fiche reste ouverte à minuit à Stockholm', () => {
    vi.useFakeTimers();
    try {
      vi.setSystemTime(new Date('2032-03-10T22:59:25Z'));
      act(() => root.render(<CmsBoard initial={fixture} />));
      click('Détails L101');
      input('dialog textarea', 'Brouillon de test');
      expect(host.querySelector('.cm-warning')).toBeNull();
      act(() => {vi.advanceTimersByTime(60000)});
      expect(el('dialog .cm-warning').textContent).toContain('10/03/2032');
      expect(el<HTMLTextAreaElement>('dialog textarea').value).toBe('Brouillon de test');
      act(() => root.render(null));
      expect(vi.getTimerCount()).toBe(0);
    } finally { vi.useRealTimers(); }
  });

  it('lit le fichier via FileReader sans File.text et accepte un BOM UTF-8', async () => {
    act(() => root.render(<CmsBoard />));
    const file = new File(['\uFEFF' + JSON.stringify(fixture)], 'test.json',{type:'application/json'});
    Object.defineProperty(file, 'text', {value:undefined});
    const reader = new FileReader();
    const loaded = new Promise<void>(resolve => reader.onloadend = () => resolve());
    const Native = FileReader;
    vi.stubGlobal('FileReader', class extends Native {constructor() {super();return reader}});
    const field = el<HTMLInputElement>('input[type=file]');
    Object.defineProperty(field, 'files', {configurable:true,value:[file]});
    await act(async () => {field.dispatchEvent(new Event('change', {bubbles:true}));await loaded;});
    expect(refs()).toEqual(['L101','L102']);
    expect(host.querySelector('[role=alert]')).toBeNull();
  });

  it('filtre les dates incluses sur deux années et totalise seulement les coûts connus, sur toutes les pages', () => {
    const op=fixture.operations[0];
    const operations:Snapshot['operations']=[
      {...op,date:'2031-12-31',cost:2.5,system:'MAG',event:'Renew'},
      {...op,date:'2032-01-01',cost:null},
      ...Array.from({length:13},()=>({...op,cost:1})),
    ];
    act(() => root.render(<CmsBoard initial={{...fixture,operations}} />));
    click('Voir le journal');
    expect(el('.cm-summary').textContent).toContain('15,5 cr.');
    expect(el('.cm-summary').textContent).toContain('1 coût inconnu exclu');
    expect(el('time').textContent).toBe('10/03/2032');
    click('Suivant');
    input('.cm-period label:nth-child(2) input','2032-01-01');
    expect(host.querySelectorAll('time')).toHaveLength(2);
    expect(el('.cm-summary b').textContent).toBe('2,5 cr.');
    input('.cm-period label:first-child input','2032-01-01');
    expect(el('.cm-summary b').textContent).toBe('Indisponible');
    input('.cm-period label:first-child input','2032-01-02');
    expect(el('[role=alert]').textContent).toContain('date de début');
    expect(host.querySelector('.cm-summary')).toBeNull();
    click('Réinitialiser');
    input('[aria-label="Type d’opération"]','Renew');
    input('[aria-label="Système"]','MAG');
    expect(el('time').textContent).toBe('31/12/2031');
    expect(el('.cm-summary b').textContent).toBe('2,5 cr.');
    expect(fixture.operations).toEqual([op]);
  });
});

it('isole la démonstration du CMS, de la recherche et des transferts de fichiers', () => {
  act(() => root.render(<CmsBoard initial={fixture} demo />));
  expect(host.querySelector('input[type=file],a')).toBeNull();
  expect(host.textContent).not.toContain('Exporter JSON');
  click('Détails L101');
  click('Client et bouquet');
  expect(host.querySelector('input[type=search],a')).toBeNull();
  expect(host.textContent).toContain('Données fictives');
});
