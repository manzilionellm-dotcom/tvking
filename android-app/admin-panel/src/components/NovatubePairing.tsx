import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { ApiError, getCurrentUser, novatubePairingApi } from '@/lib/api';
import { createSingleFlight } from '@/lib/robust';
import { Alert } from './ui';

// Le parcours MAC reste accessible tel quel. Les deux formulaires ne sont
// jamais présents ensemble : Entrée ne peut pas déclencher l'autre opération.
export function NovatubePairing({ disabled, onLogout, children }: {
  disabled: boolean; onLogout: () => void; children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  if (getCurrentUser()?.role !== 'super_admin') return <>{children}</>;
  if (open) return <PairingForm onClose={() => setOpen(false)} onLogout={onLogout} />;
  return (
    <>
      <button type="button" disabled={disabled} onClick={() => setOpen(true)}
        className="flex w-full items-center gap-3 rounded-xl border border-sky-400/40 bg-sky-400/10 p-4 text-left transition hover:border-sky-300 hover:bg-sky-400/15 disabled:opacity-50">
        <svg aria-hidden="true" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
          className="shrink-0 text-sky-300" strokeWidth="1.7" strokeLinecap="round">
          <rect x="2" y="4" width="20" height="14" rx="3" />
          <path d="M8 21h8M10 8l5 3-5 3z" />
        </svg>
        <span className="flex-1">
          <span className="block font-semibold">Activer NovaTube MAX TV</span>
          <span className="block text-sm text-sky-200">Code à 6 chiffres · Liste M3U</span>
        </span>
        <span aria-hidden="true" className="text-xl text-sky-200">→</span>
      </button>
      {children}
    </>
  );
}

// L'URL peut contenir des identifiants en paramètres de requête. Ne jamais
// afficher une erreur brute du serveur qui pourrait les répercuter.
function failure(error: unknown) {
  switch (error instanceof ApiError ? error.status : 0) {
    case 400: return 'Vérifiez les six chiffres et le lien M3U.';
    case 403: return 'Seul le propriétaire du panel peut associer cette liste.';
    case 404: return 'Code invalide ou expiré. Vérifiez le code affiché dans NovaTube.';
    case 409: return 'Cet appareil est déjà configuré. Gérez sa liste depuis la rubrique Listes.';
    case 422: return 'La licence de cet appareil est inactive. Vérifiez sa fiche avant de continuer.';
    case 429: return 'Trop de tentatives. Patientez avant de réessayer.';
    case 503: return 'Service momentanément indisponible. Réessayez dans un instant.';
    default: return 'Enregistrement non confirmé. Vérifiez la liste sur l’appareil avant de réessayer.';
  }
}

function validUrl(value: string) {
  if (!/^https?:\/\//i.test(value) || /[\s\\]/.test(value)) return false;
  try {
    const url = new URL(value);
    return !!url.hostname && !url.username && !url.password;
  } catch { return false; }
}

const field = 'w-full min-w-0 rounded-lg border border-white/15 bg-slate px-3 py-3 text-base focus:border-sky-300 focus:ring-2 focus:ring-sky-400/30';
const smallButton = 'min-h-11 rounded-lg border border-white/15 px-3 text-sm font-medium hover:bg-white/10 disabled:opacity-50';

export function PairingForm({ onClose, onLogout }: { onClose?: () => void; onLogout: () => void }) {
  const [code, setCode] = useState('');
  const [url, setUrl] = useState('');
  const [label, setLabel] = useState('');
  const [showUrl, setShowUrl] = useState(false);
  const [copied, setCopied] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const codeInput = useRef<HTMLInputElement>(null);
  const flight = useRef(createSingleFlight());
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  const codeOk = /^\d{6}$/.test(code);
  const urlOk = validUrl(url.trim());

  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      if (codeInput.current?.value === code) setCopied('Copié');
    } catch {
      codeInput.current?.select();
      setCopied('Copiez le texte sélectionné.');
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!codeOk || !urlOk || done || getCurrentUser()?.role !== 'super_admin') return;
    await flight.current.run(async () => {
      setBusy(true);
      setError('');
      setShowUrl(false);
      const controller = new AbortController();
      pending.current = controller;
      const timer = window.setTimeout(() => controller.abort(), 20_000);
      try {
        const receipt = await novatubePairingApi.activate({
          code, m3u_url: url.trim(), label: label.trim() || undefined,
        }, controller.signal);
        // Une réponse HTTP 200, à elle seule, ne confirme ni l'enregistrement
        // de la source ni sa réception côté appareil.
        if (receipt.ok !== true || receipt.activated !== true ||
            !Number.isSafeInteger(receipt.source_rev) || receipt.source_rev < 1) {
          throw new Error('unconfirmed');
        }
        setCode('');
        setCopied('');
        setUrl('');
        setLabel('');
        setDone(true);
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) { onLogout(); return; }
        setError(failure(e));
      } finally {
        window.clearTimeout(timer);
        pending.current = null;
        setBusy(false);
      }
    });
  }

  return (
    <section aria-labelledby="pair-title" className="space-y-5">
      {onClose && <button type="button" onClick={onClose} disabled={busy}
        className="min-h-11 text-sm font-medium text-sky-200 hover:underline disabled:opacity-50">
        ← Retour à l’activation par MAC
      </button>}
      <div>
        <h2 id="pair-title" className="text-xl font-semibold">NovaTube MAX TV</h2>
        {!done && <p className="mt-1 text-sm leading-relaxed text-ink-secondary">
          Ajoutez la première liste d’un appareil en essai ou sous licence. Sa durée reste inchangée.
        </p>}
      </div>
      {done ? (
        <div>
          <Alert tone="ok">Liste enregistrée. Laissez NovaTube ouvert pour la synchronisation automatique.</Alert>
          <button type="button" className={smallButton} onClick={() => setDone(false)}>
            Activer un autre appareil
          </button>
        </div>
      ) : (
        <form autoComplete="off" onSubmit={submit} aria-busy={busy} onChange={() => setError('')}>
          <fieldset disabled={busy} className="min-w-0 space-y-5">
            <div>
              <label htmlFor="pair-code" className="text-sm font-medium">Code à 6 chiffres affiché dans NovaTube</label>
              <div className="mt-2 flex gap-2">
                <input id="pair-code" ref={codeInput} autoFocus required value={code}
                  dir="ltr" inputMode="numeric" autoComplete="off" spellCheck={false}
                  className={field + ' text-center font-mono text-xl tracking-[0.16em]'}
                  placeholder="000000" aria-invalid={!!code && !codeOk}
                  onChange={event => {
                    // Conserver les zéros en tête, tolérer un espace entre les
                    // groupes et refuser un code trop long sans le tronquer.
                    setCode(event.target.value.replace(/\s/g, ''));
                    setCopied('');
                  }} />
                <button type="button" disabled={!codeOk} onClick={copy} className={smallButton}
                  aria-label="Copier le code">
                  {copied === 'Copié' ? 'Copié' : 'Copier'}
                </button>
              </div>
              <div role="status" className="mt-1 text-sm text-ink-secondary">
                {copied === 'Copié' ? <span className="sr-only">Code copié</span> : copied}
                {code && !codeOk && 'Entrez exactement six chiffres.'}
              </div>
            </div>
            <div>
              <label htmlFor="pair-url" className="text-sm font-medium">Lien M3U</label>
              <div className="mt-2 flex gap-2">
                <input id="pair-url" value={url} required type={showUrl ? 'text' : 'password'}
                  dir="ltr" inputMode="url" autoCapitalize="none" autoComplete="new-password" spellCheck={false}
                  placeholder="https://…" className={field} aria-invalid={!!url && !urlOk}
                  onChange={event => setUrl(event.target.value)} />
                <button type="button" className={smallButton} aria-controls="pair-url"
                  onClick={() => setShowUrl(!showUrl)}>{showUrl ? 'Masquer' : 'Afficher'}</button>
              </div>
              {url && !urlOk && <p role="alert" className="mt-1 text-sm text-ink-secondary">
                Collez un lien HTTP ou HTTPS valide, sans identifiants avant le nom du serveur.
              </p>}
            </div>
            <div>
              <label htmlFor="pair-label" className="text-sm font-medium">Nom de la liste <span className="text-ink-secondary">(facultatif)</span></label>
              <input id="pair-label" maxLength={80} value={label} onChange={event => setLabel(event.target.value)}
                placeholder="Salon" className={field + ' mt-2'} />
            </div>
            {error && <Alert>{error}</Alert>}
            <button type="submit" disabled={busy || !codeOk || !urlOk}
              className="w-full rounded-xl bg-sky-300 px-4 py-3.5 text-base font-semibold text-obsidian transition hover:bg-sky-200 disabled:cursor-not-allowed disabled:opacity-50">
              {busy ? 'Enregistrement…' : 'Activer la liste'}
            </button>
          </fieldset>
        </form>
      )}
    </section>
  );
}
