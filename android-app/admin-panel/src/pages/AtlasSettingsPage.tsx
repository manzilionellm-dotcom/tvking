import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { AppLayout } from '@/components/AppLayout';
import { ApiError, atlasSettingsApi, type AtlasSettings } from '@/lib/api';
import { displayMac } from '@/lib/mac';

const groups = [
  ['Appareils et accès', [
    ['DNS / Serveurs', 'Ajouter ou modifier un serveur proposé.', '/servers'],
    ['Utilisateurs MAC', 'Rechercher un appareil ou ouvrir sa fiche.', '/devices'],
    ['Code d’activation', 'Activer un appareil avec son code existant.', '/activate'],
    ['Date d’expiration', 'Consulter ou modifier l’échéance d’une licence active.', '/activations'],
    ['Démo et essais', 'Configurer la durée d’essai existante.', '/tarifs'],
  ]],
  ['Apparence et diffusion', [
    ['Notifications', 'Créer et gérer les annonces diffusées aux apps.', '/notifications'],
    ['Thèmes des apps', 'Modifier le thème par plateforme.', '/theme'],
    ['Publicité', 'Gérer la publicité existante.', '/ad'],
    ['Carrousel cinéma et TMDB', 'Gérer les fonds et retrouver l’import TMDB.', '/home-manager'],
    ['Mise à jour à distance', 'Ouvrir les réglages de mise à jour existants.', '/force-update'],
    ['Applications et distribution', 'Consulter les paramètres et liens par application.', '/apps'],
  ]],
] as const;

export function AtlasSettingsPage({ onLogout }: { onLogout: () => void }) {
  const [settings, setSettings] = useState<AtlasSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');

  useEffect(() => {
    let alive = true;
    atlasSettingsApi.get().then(value => {
      if (alive) setSettings(value);
    }).catch(error => {
      if (!alive) return;
      if (error instanceof ApiError && error.status === 401) onLogout();
      else setErr('Impossible de charger les réglages. Recharge la page avant de réessayer.');
    });
    return () => { alive = false; };
  }, [onLogout]);

  async function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!settings || busy) return;
    if (settings.login.enabled &&
      !confirm('Enregistrer cette apparence ? Le titre et le texte sont visibles sur les versions TV compatibles.')) return;
    setBusy(true); setMsg(''); setErr('');
    try {
      setSettings(await atlasSettingsApi.save(settings));
      setMsg('Réglages enregistrés.');
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) onLogout();
      else setErr(error instanceof ApiError ? error.message : 'Enregistrement impossible.');
    } finally { setBusy(false); }
  }

  function login(patch: Partial<AtlasSettings['login']>) {
    setMsg('');
    setSettings(prev => prev ? { ...prev, login: { ...prev.login, ...patch } } : prev);
  }

  const field = 'w-full rounded-md border border-white/10 bg-slate px-3 py-2 text-sm focus:ring-1 focus:ring-accent';
  return (
    <AppLayout title="Configuration Atlas" subtitle="Les réglages des applications au même endroit" onLogout={onLogout}>
      {err && <p role="alert" className="mb-4 text-sm text-accent-bright">{err}</p>}
      {msg && <p role="status" className="mb-4 text-sm text-success">{msg}</p>}
      {settings && (
        <form onSubmit={save} className="mb-6 space-y-4 rounded-xl border border-white/10 bg-midnight p-4 sm:p-6">
          <fieldset disabled={busy} className="grid gap-6 lg:grid-cols-2">
            <section aria-labelledby="format-mac" className="min-w-0 space-y-3">
              <h2 id="format-mac" className="font-semibold">Longueur affichée du code MAC</h2>
              <label className="block text-sm" htmlFor="mac-visible">Caractères visibles dans la liste des appareils</label>
              <select id="mac-visible" className={field} value={settings.macVisible} onChange={(e) => {
                setMsg('');
                setSettings({ ...settings, macVisible: Number(e.target.value) as AtlasSettings['macVisible'] });
              }}>
                <option value="12">Code complet (12)</option>
                <option value="8">8 derniers caractères</option>
                <option value="6">6 derniers caractères</option>
                <option value="4">4 derniers caractères</option>
              </select>
              <p className="font-mono text-sm text-accent-bright">{displayMac('MK:00:11:22:33:44', settings.macVisible)}</p>
              <p className="text-xs text-ink-secondary">Aperçu fictif. La fiche conserve le code complet. Aucun identifiant, droit ni appareil ne change.</p>
            </section>
            <section aria-labelledby="activation-look" className="min-w-0 space-y-3">
              <h2 id="activation-look" className="font-semibold">Écran de connexion / activation TV</h2>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={settings.login.enabled} onChange={e => login({ enabled: e.target.checked })} />
                Activer la personnalisation
              </label>
              <label className="block space-y-1 text-sm">Titre personnalisé
                <input className={field} maxLength={40} value={settings.login.title} onChange={e => login({ title: e.target.value })} />
              </label>
              <label className="block space-y-1 text-sm">Texte d’accueil
                <input className={field} maxLength={100} value={settings.login.subtitle} onChange={e => login({ subtitle: e.target.value })} />
              </label>
              <div className="space-y-1">
                <label htmlFor="atlas-style" className="block text-sm">Style</label>
                <select id="atlas-style" className={field} value={settings.login.look} onChange={e => login({ look: e.target.value as AtlasSettings['login']['look'] })}>
                  <option value="classic">Classique</option><option value="amber">Ambre cinéma</option>
                </select>
              </div>
              <div aria-label="Aperçu de la connexion" className={settings.login.look === 'amber'
                ? 'break-words rounded-lg border border-amber-400/40 bg-amber-950/30 p-3'
                : 'break-words rounded-lg border border-white/10 bg-obsidian p-3'}>
                <p className="text-sm font-bold">{settings.login.title || 'Activation TV'}</p>
                <p className="text-xs text-ink-secondary">{settings.login.subtitle || 'Texte par défaut de l’application'}</p>
              </div>
              <p className="text-xs text-ink-secondary">Réglage visuel uniquement. Aucun prix, code, identifiant ni contrôle d’accès ne change.</p>
            </section>
          </fieldset>
          <button type="submit" disabled={busy} className="rounded-md bg-accent px-4 py-2 text-sm font-bold text-black disabled:opacity-50">
            {busy ? 'Enregistrement…' : 'Enregistrer la configuration'}
          </button>
        </form>
      )}
      <div className="grid min-w-0 gap-4 lg:grid-cols-2">
        {groups.map(([group, entries]) => (
          <section key={group} className="min-w-0 rounded-xl border border-white/10 bg-midnight p-4 sm:p-6">
            <h2 className="mb-3 font-semibold">{group}</h2>
            <ul className="space-y-2">{entries.map(([label, desc, to]) => (
              <li key={to}>
                <Link to={to} className="block rounded-md border border-white/10 p-3 hover:border-accent focus-visible:ring-2 focus-visible:ring-accent">
                  <span className="block text-sm font-semibold">{label}</span>
                  <span className="block text-xs text-ink-secondary">{desc}</span>
                </Link>
              </li>
            ))}</ul>
          </section>
        ))}
      </div>
    </AppLayout>
  );
}
