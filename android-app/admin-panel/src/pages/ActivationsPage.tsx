import { useEffect, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { AppLayout } from '@/components/AppLayout';
import { licensesApi, getCurrentUser, type License, ApiError } from '@/lib/api';
import { formatDateTime } from '@/lib/utils';

export function ActivationsPage({ onLogout }: { onLogout: () => void }) {
  const navigate = useNavigate();
  const [items, setItems] = useState<License[]>([]);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [edit, setEdit] = useState<License | null>(null);
  const [date, setDate] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState('');
  const superAdmin = getCurrentUser()?.role === 'super_admin';

  async function saveExpiration(event: FormEvent) {
    event.preventDefault();
    if (!edit || edit.expires_at === null || busy) return;
    const value = new Date(date).getTime();
    if (!Number.isFinite(value) || value <= Date.now()) {
      setErr('Choisis une date et une heure futures.');
      return;
    }
    if (!window.confirm(`Modifier la date d’expiration de cet appareil vers le ${formatDateTime(value)} ?`)) return;
    setBusy(true); setErr(null); setFeedback('');
    try {
      const updated = await licensesApi.setExpiration(edit.id, value, edit.expires_at);
      setItems(prev => prev.map(item => item.id === edit.id ? { ...item, expires_at: updated.expires_at } : item));
      setEdit(null);
      setFeedback('Date d’expiration enregistrée.');
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onLogout();
      else setErr(e instanceof ApiError ? e.message : 'Date non enregistrée.');
    } finally { setBusy(false); }
  }

  useEffect(() => {
    let active = true;
    licensesApi.list()
      .then((r) => { if (active) { setItems(r.items); setErr(null); } })
      .catch((e) => {
        if (!active) return;
        if (e instanceof ApiError && e.status === 401) onLogout();
        else setErr(e.message);
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [onLogout]);

  return (
    <AppLayout
      title="Activations"
      subtitle="Licences actives, expirées et gelées sur toutes les apps."
      onLogout={onLogout}
      actions={
        <button
          onClick={() => navigate('/activate')}
          className="rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-black transition duration-150 hover:bg-accent-bright"
        >
          + Activer un MAC
        </button>
      }
    >
      {err && (
        <div className="mb-4 rounded-lg border border-accent/30 bg-accent/10 px-4 py-3 text-sm">{err}</div>
      )}

      {feedback && <p role="status" className="mb-3 text-sm text-success">{feedback}</p>}
      {edit && (
        <form onSubmit={saveExpiration} className="mb-4 space-y-3 rounded-xl border border-white/10 bg-midnight p-4">
          <h2 className="font-semibold">Modifier l’échéance</h2>
          <p className="text-sm text-ink-secondary">{edit.app_name || 'Application'} · {edit.device_mac || 'Appareil'} · Date actuelle : {formatDateTime(edit.expires_at)}</p>
          <label htmlFor="exact-expiry" className="block text-sm">Nouvelle date et heure (heure locale)</label>
          <input id="exact-expiry" className="rounded-md border border-white/10 bg-slate p-2 text-sm" required type="datetime-local" value={date} disabled={busy} onChange={(e) => setDate(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <button type="submit" className="rounded bg-accent px-3 py-2 text-sm text-black" disabled={busy}>Enregistrer l’échéance</button>
            <button type="button" className="rounded border border-white/10 px-3 py-2 text-sm" disabled={busy} onClick={() => setEdit(null)}>Annuler</button>
          </div>
        </form>
      )}

      <div className="overflow-x-auto rounded-xl border border-white/5">
        <table className="w-full text-sm">
          <thead className="bg-midnight">
            <tr className="text-left text-[10px] uppercase tracking-widest text-ink-tertiary">
              <th className="px-4 py-3">Client</th>
              <th className="px-4 py-3">App</th>
              <th className="px-4 py-3">Device MAC</th>
              <th className="px-4 py-3">Plan</th>
              <th className="px-4 py-3">Statut</th>
              <th className="px-4 py-3">Expire le</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-white/5">
            {loading && Array.from({ length: 5 }).map((_, i) => (
              <tr key={i} className="bg-obsidian">
                <td className="px-4 py-3" colSpan={6}>
                  <div className="h-4 w-full animate-pulse rounded bg-white/5" />
                </td>
              </tr>
            ))}
            {!loading && items.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-10 text-center">
                  <p className="text-sm text-ink-secondary">Aucune activation — Activer un appareil</p>
                  <Link
                    to="/activate"
                    className="mt-3 inline-flex rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-black transition duration-150 hover:bg-accent-bright"
                  >
                    Activer un appareil
                  </Link>
                </td>
              </tr>
            )}
            {items.map((l) => (
              <tr key={l.id} className="bg-obsidian transition duration-150 hover:bg-midnight">
                <td className="px-4 py-3 font-medium">{l.customer_name || l.customer_email || '—'}</td>
                <td className="px-4 py-3">{l.app_name || '—'}</td>
                <td className="px-4 py-3 font-mono text-xs text-accent">{l.device_mac}</td>
                <td className="px-4 py-3 text-ink-secondary uppercase tracking-wider text-[10px]">{l.plan}</td>
                <td className="px-4 py-3">
                  <span className={`rounded-sm px-2 py-0.5 text-[9px] uppercase tracking-widest ${statusClass(l.status)}`}>
                    {l.status}
                  </span>
                </td>
                <td className="px-4 py-3 text-ink-tertiary">{formatDateTime(l.expires_at)}
                  {superAdmin && l.status === 'active' && l.expires_at !== null && l.expires_at > Date.now() && (
                    <button type="button" disabled={busy} className="ml-2 whitespace-nowrap text-accent-bright underline"
                      onClick={() => { setEdit(l); setDate(''); setErr(null); setFeedback(''); }}>
                      Modifier la date
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AppLayout>
  );
}

function statusClass(s: string): string {
  switch (s) {
    case 'active':  return 'bg-accent/20 text-accent';
    case 'expired': return 'bg-white/5 text-ink-tertiary';
    case 'frozen':  return 'bg-champagne/15 text-champagne';
    case 'banned':  return 'bg-accent/30 text-accent-bright';
    case 'pending': return 'bg-white/10 text-ink-secondary';
    default:        return 'bg-white/5 text-ink-tertiary';
  }
}
