import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AppLayout } from '@/components/AppLayout';
import { getCurrentUser, panelAlertsApi, type PanelAlertEvent, type AlertPage } from '@/lib/api';
import { readPanelTarget } from '@/lib/panel-links';
import { formatDateTime } from '@/lib/utils';

function validEvent(value: PanelAlertEvent): boolean {
  return value?.v === 1 && ['new_device', 'activation', 'problem'].includes(value.type)
    && /^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$/.test(value.event_id)
    && Number.isSafeInteger(value.seq) && value.seq > 0
    && Number.isSafeInteger(value.created_at) && value.created_at > 0
    && !Number.isNaN(new Date(value.created_at).getTime())
    && typeof value.title === 'string' && value.title.length > 0 && value.title.length <= 96
    && typeof value.message === 'string' && value.message.length <= 240
    && !!readPanelTarget(value.url, window.location.origin);
}

export function PanelAlertsPage({ onLogout }: { onLogout: () => void }) {
  if (getCurrentUser()?.role !== 'super_admin') return <AppLayout title="Alertes du panneau" onLogout={onLogout}><p>Cette page est réservée au propriétaire du panneau.</p></AppLayout>;
  return <Pages key={getCurrentUser()?.id} onLogout={onLogout} />;
}

function Pages({ onLogout }: { onLogout: () => void }) {
  // Seuls les curseurs restent en mémoire, jamais tout le journal du compte.
  const [stack, setStack] = useState<AlertPage[]>([{}]);
  const page = stack[stack.length - 1];
  return <Inbox key={stack.length} onLogout={onLogout} page={page}
    open={next => setStack([...stack, next])} back={stack.length > 1 ? () => setStack(stack.slice(0, -1)) : undefined}
    reset={() => setStack([{}])} />;
}

function Inbox({ onLogout, page, open, back, reset }: {
  onLogout: () => void; page: AlertPage; open: (page: AlertPage) => void; back?: () => void; reset: () => void;
}) {
  const [next, setNext] = useState<AlertPage>();
  const [pending, setPending] = useState<number>();
  const [items, setItems] = useState<PanelAlertEvent[]>([]);
  const [unread, setUnread] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [marking, setMarking] = useState(false);
  const busy = useRef(false);
  const markingRef = useRef(false);
  const alive = useRef(true);
  const cursor = useRef<number | undefined>();
  const abort = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    if (busy.current || getCurrentUser()?.role !== 'super_admin') return;
    busy.current = true;
    const request = new AbortController();
    const userId = getCurrentUser()?.id;
    abort.current = request;
    try {
      const result = await panelAlertsApi.events(cursor.current, request.signal, page);
      if (!alive.current || request.signal.aborted || getCurrentUser()?.id !== userId || getCurrentUser()?.role !== 'super_admin') return;
      if (result?.ok !== true || !Array.isArray(result.items) || !result.items.every(validEvent)
          || !!page.incident !== (result.view === 'history')
          || (result.next_before != null && (!Number.isSafeInteger(result.next_before) || result.next_before < 1))) throw new Error();
      if (result.view === 'history') {
        setItems(result.items);
        setNext(result.next_before ? { ...page, before: result.next_before } : undefined);
      } else {
        if (!Number.isSafeInteger(result.next_cursor) || result.next_cursor < (cursor.current || 0)
          || !Number.isSafeInteger(result.unread_count) || result.unread_count < 0) throw new Error();
        if (result.view === 'incidents') {
          if (!Number.isSafeInteger(result.unread_incidents) || result.unread_incidents! < 0 ||
            !result.items.every(item => Number.isSafeInteger(item.occurrences) && item.occurrences! > 0
              && /^P[0-3]$/.test(item.priority || '') && Number.isSafeInteger(item.recent_devices)
              && (item.scope === 'individual' || item.scope === 'collective'))) throw new Error();
          setPending(result.unread_incidents);
          setNext(result.next_before ? { before: result.next_before, through: result.next_cursor } : undefined);
          setItems(result.items);
        } else {
          if (page.before || result.view != null) throw new Error();
          cursor.current = result.next_cursor;
          setItems((current) => {
            const byId = new Map(current.map((item) => [item.event_id, item]));
            for (const item of result.items) byId.set(item.event_id, item);
            return Array.from(byId.values()).sort((a, b) => b.seq - a.seq).slice(0, 200);
          });
        }
        setUnread(result.unread_count);
      }
      setError(null);
    } catch {
      if (alive.current && !request.signal.aborted) setError('Les alertes n’ont pas pu être actualisées. Les éléments déjà reçus sont conservés.');
    } finally {
      if (abort.current === request) {
        busy.current = false;
        if (alive.current) setLoading(false);
      }
    }
  }, [page]);
  useEffect(() => {
    alive.current = true;
    busy.current = false;
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, 30_000);
    const focus = () => { void refresh(); };
    window.addEventListener('focus', focus);
    return () => { alive.current = false; abort.current?.abort(); window.clearInterval(timer); window.removeEventListener('focus', focus); };
  }, [refresh]);

  async function markRead(item: PanelAlertEvent) {
    if (markingRef.current || getCurrentUser()?.role !== 'super_admin') return;
    markingRef.current = true;
    setMarking(true);
    try {
      const result = pending == null ? await panelAlertsApi.read([item.event_id])
        : await panelAlertsApi.readIncident(item.event_id);
      if (result?.ok !== true) throw new Error();
      if (!alive.current) return;
      // La relecture confirme les compteurs. Une requête plus ancienne ne doit
      // pas écraser la nouvelle réponse après une lecture concurrente.
      abort.current?.abort();
      busy.current = false;
      if (cursor.current != null) {
        setItems(current => current.map(e => e.event_id === item.event_id ? { ...e, read_at: Date.now() } : e));
      }
      void refresh();
    } catch { if (alive.current) setError('La lecture de ces alertes n’a pas pu être enregistrée.'); }
    finally { markingRef.current = false; if (alive.current) setMarking(false); }
  }

  return <AppLayout title="Alertes du panneau" subtitle="Événements confirmés et problèmes détectés" onLogout={onLogout}>
    <div className="mb-4 flex max-w-3xl flex-wrap items-center justify-between gap-3">
      <p className="text-sm text-ink-secondary">
        {pending != null && `${pending} dossier${pending === 1 ? '' : 's'} non lu${pending === 1 ? '' : 's'} · `}
        {page.incident ? 'Historique du dossier' : unread == null ? 'Vérification…' : `${unread} alerte${unread === 1 ? '' : 's'} non lue${unread === 1 ? '' : 's'}`}</p>
      {back && <button type="button" className="text-sm text-accent underline" onClick={back}>Retour</button>}
      {back && <button type="button" className="text-sm text-accent underline" onClick={reset}>Derniers dossiers</button>}
      <Link to="/account" className="text-sm text-accent underline">Préférences et notifications sur ce téléphone</Link>
    </div>
    {error && <p role="alert" className="mb-4 max-w-3xl rounded-md border border-accent/30 p-3 text-sm text-accent-bright">{error}</p>}
    {loading && <p role="status">Chargement des alertes…</p>}
    {!loading && !error && items.length === 0 && <p>Aucune alerte reçue.</p>}
    <div className="max-w-3xl space-y-3">
      {items.map((item) => <article key={item.event_id} className="rounded-xl border border-white/10 bg-midnight p-4">
        <div className="flex flex-wrap items-start justify-between gap-2"><h2 className="font-semibold">{pending != null && `${item.priority} · `}{item.title}
          {pending != null && item.occurrences! > 1 && ` · ${item.occurrences} occurrences`}</h2><time className="text-xs text-ink-tertiary" dateTime={new Date(item.created_at).toISOString()}>{formatDateTime(item.created_at)}</time></div>
        <p className="mt-2 text-sm text-ink-secondary">{item.message}
          {pending != null && item.scope === 'collective' && ` Signal collectif sur ${item.recent_devices} appareils en dix minutes.`}</p>
        <div className="mt-3 flex flex-wrap items-center gap-4 text-xs">
          <Link className="text-accent underline" to={readPanelTarget(item.url, window.location.origin)!.url}>{item.type === 'problem' ? 'Ouvrir le diagnostic' : 'Ouvrir la fiche'}</Link>
          {pending != null && item.occurrences! > 1 && <button type="button" className="text-accent underline"
            onClick={() => open({ incident: item.event_id })}>Historique</button>}
          {item.read_at == null ? <button type="button" disabled={marking} className="text-ink-secondary underline disabled:opacity-50" onClick={() => { void markRead(item); }}>
            {pending != null && item.occurrences! > 1 ? 'Marquer le dossier comme lu' : 'Marquer comme lue'}</button> : <span className="text-ink-tertiary">Lue</span>}
        </div>
      </article>)}
      {next && <button type="button" className="text-sm text-accent underline" onClick={() => open(next)}>Plus anciennes</button>}
    </div>
  </AppLayout>;
}
