import { useState, useRef, useEffect, type FormEvent } from 'react';
import { ApiError, getCurrentUser, request } from '@/lib/api';

type Finding = {
  topic: string;
  n: number;
  start: number;
  end: number;
  evidence: string;
  cause: string;
  confidence: string;
  action: string;
  verify: string;
};
type Details = {
  mac: string;
  app: string | null;
  model: string | null;
  version: string | null;
  android: string | null;
  recent: boolean;
  last_seen: number | null;
  blocked: string | null;
  dvr: boolean | null;
  playback: null | {
    first_frame_ms: number | null;
    zap_ms: number | null;
    latest: number;
    frames: number;
    zap_frames: number;
  };
  licenses: { app: string; plan: string; stored: string; effective: string; expires: number | null }[];
  sources: { type: string; updated: number }[] | null;
  revisions:
    | {
        rev: number;
        state: string;
        item_count: number;
        acked_at: number | null;
        rollback_of: number | null;
      }[]
    | null;
  orders: {
    id: string;
    kind: string;
    state: string;
    created: number;
    revision: number | null;
    received: number | null;
    applied: number | null;
    failed: number | null;
  }[];
  imports?: {
    id: string;
    family: string;
    revision: number;
    state: string;
    confirmed: boolean;
    stamp: number;
    updated: boolean;
  }[];
  incidents: { source_kind: string; n: number; latest: number }[] | null;
  findings: Finding[];
};
type ResponseData = { devices: Details[]; findings?: Finding[]; truncated?: boolean };
const states: Record<string, string> = {
  created: 'EN ATTENTE',
  sent: 'ENVOYÉ',
  received: 'REÇU',
  applied: 'APPLIQUÉ',
  config_saved: 'CONFIGURATION ENREGISTRÉE · IMPORT NON CONFIRMÉ',
  failed: 'ÉCHEC',
  expired: 'EXPIRÉ',
  unconfirmed: 'NON CONFIRMÉ',
  active: 'ACTIVE',
  inactive: 'INACTIVE',
  banned: 'BLOQUÉE',
  frozen: 'GELÉE',
};
function when(ms: number | null) {
  return ms ? new Date(ms).toLocaleString('fr-FR') : 'non renseigné';
}
function time(ms: number | null) {
  return ms == null ? 'non mesuré' : ms + ' ms';
}
function Findings({ items }: { items: Finding[] }) {
  return (
    <>
      {items.map((f) => (
        <div key={f.topic} className="mb-4">
          <strong>
            {f.topic} · {f.cause}
          </strong>
          <p>
            {when(f.start)} – {when(f.end)} · n = {f.n} · confiance {f.confidence}
          </p>
          <p>{f.evidence}</p>
          <p>
            {f.action} · {f.verify}
          </p>
        </div>
      ))}
    </>
  );
}
function DeviceReport({ device: d }: { device: Details }) {
  return (
    <div className="mb-4">
      <strong>
        {d.mac} · {d.app ?? 'Application non identifiée'} · {d.version ?? 'version inconnue'}
      </strong>
      <p>
        {d.model ?? 'Modèle inconnu'} · Android {d.android ?? 'inconnu'} ·{' '}
        {d.recent ? 'Contact récent' : 'Connexion non confirmée'} · {when(d.last_seen)}
      </p>
      <p>DVR {d.dvr == null ? 'non renseigné' : d.dvr ? 'autorisé' : 'désactivé'} · Cast non mesuré</p>
      {d.blocked && <p>État de l’appareil · {d.blocked}</p>}
      {d.licenses.map((l) => (
        <p key={l.app}>
          Licence {l.app} · {l.plan} · {states[l.effective] ?? l.effective}
          {l.stored !== l.effective && ' (état enregistré ' + l.stored + ')'} · échéance {when(l.expires)}
        </p>
      ))}
      {!d.licenses.length && <p>Aucune licence trouvée dans le registre commun</p>}
      {d.playback && (
        <p>
          Première image moyenne {time(d.playback.first_frame_ms)} ({d.playback.frames} images) · zapping
          moyen {time(d.playback.zap_ms)} ({d.playback.zap_frames} images) · dernier rapport{' '}
          {when(d.playback.latest)}
        </p>
      )}
      <Findings items={d.findings} />
      <details>
        <summary>Listes, opérations et incidents</summary>
        {d.sources?.map((s, i) => (
          <p key={i}>
            Configuration {s.type} · {when(s.updated)}
          </p>
        ))}
        {d.revisions?.map((r) => (
          <p key={r.rev}>
            Révision {r.rev} · {r.item_count} listes · {r.state}
            {r.rollback_of != null && ' · restauration de ' + r.rollback_of} · accusé {when(r.acked_at)}
          </p>
        ))}
        {d.orders.map((o) => (
          <p key={o.id}>
            {o.id} · {o.kind} · {when(o.created)} · {states[o.state] ?? o.state}
            {o.revision != null && ' · révision ' + o.revision}
            {o.received && ' · reçu ' + when(o.received)}
            {o.applied && ' · appliqué ' + when(o.applied)}
            {o.failed && ' · échec ' + when(o.failed)}
          </p>
        ))}
        {d.imports?.map((o) => (
          <p key={o.family + o.id}>
            {o.family} · {o.id} · révision {o.revision}·{' '}
            {o.confirmed ? 'Import confirmé' : 'Import non confirmé'} ({o.state}) ·{' '}
            {o.updated ? 'Mise à jour' : 'Création'} {when(o.stamp)}
          </p>
        ))}
        {d.incidents?.map((x) => (
          <p key={x.source_kind}>
            {x.source_kind} · {x.n} signalements · dernier {when(x.latest)}
          </p>
        ))}
        <p>Au plus 20 opérations, 5 révisions et 7 jours de signalements.</p>
      </details>
    </div>
  );
}

// Recherche volontaire, indépendante du sondage de la boîte noire. La fermeture
// annule la lecture et efface les données. Le code ne passe jamais dans l'URL.
export function Diagnostic({ onLogout }: { onLogout: () => void }) {
  const [data, setData] = useState<ResponseData | null>(null);
  const [message, setMessage] = useState('');
  const pending = useRef<AbortController | null>(null);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => () => pending.current?.abort(), []);
  if (getCurrentUser()?.role !== 'super_admin') return null;
  function clear() {
    pending.current?.abort();
    pending.current = null;
    if (field.current) field.current.value = '';
    setData(null);
    setMessage('');
  }
  async function search(event: FormEvent) {
    event.preventDefault();
    const query = field.current?.value.trim() ?? '';
    clear();
    const controller = new AbortController();
    pending.current = controller;
    setMessage('Analyse en cours…');
    try {
      const row = await request<ResponseData>('/api/v1/diagnostic', {
        method: 'POST',
        body: { query },
        signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      setData(row);
      setMessage(
        row.truncated ? 'Cinq appareils affichés. Préciser la MAC pour cibler une autre fiche.' : '',
      );
    } catch (e) {
      if (controller.signal.aborted) return;
      const status = e instanceof ApiError ? e.status : 0;
      if (status === 401) {
        onLogout();
        return;
      }
      setMessage(
        status === 404
          ? 'Aucune correspondance ou service indisponible.'
          : status === 409
            ? 'Plusieurs associations, préciser l’appareil.'
            : status === 429
              ? 'Limite de recherches atteinte. Réessayer dans une minute.'
              : 'Diagnostic indisponible.',
      );
    }
  }
  return (
    <details
      className="mb-4 max-w-3xl"
      onToggle={(e) => {
        if (!e.currentTarget.open) clear();
      }}
    >
      <summary>Diagnostic ATLAS AI</summary>
      <form onSubmit={search} className="mb-4 flex max-w-3xl flex-wrap items-end gap-3">
        <label className="min-w-[240px] flex-1">
          Code, MAC, identifiant client ou opération · vide pour le parc
          <input
            ref={field}
            maxLength={96}
            autoComplete="off"
            spellCheck={false}
            className="w-full rounded-md border border-white/5 bg-slate px-3 py-2 text-sm outline-none focus:ring-1 focus:ring-accent"
          />
        </label>
        <button
          type="submit"
          className="rounded-md bg-accent px-4 py-2 text-sm font-semibold text-black hover:bg-accent-bright"
        >
          Analyser
        </button>
      </form>
      <div role="status" className="text-sm">
        {message}
      </div>
      {data && (
        <div className="text-sm">
          {data.findings && <Findings items={data.findings} />}
          {data.devices.map((d) => (
            <DeviceReport key={d.mac} device={d} />
          ))}
        </div>
      )}
    </details>
  );
}
