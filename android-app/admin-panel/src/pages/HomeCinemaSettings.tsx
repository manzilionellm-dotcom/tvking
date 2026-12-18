import { useEffect, useRef, useState } from 'react';
import { ApiError, homeCinemaApi, type CinemaApp, type CinemaSettings, type CinemaSlide } from '@/lib/api';

const emptySlide = (): CinemaSlide => ({ title: '', details: '', image: '', rating: null });
const field = 'w-full rounded-md border border-white/15 bg-black/20 px-3 py-2';
const button = 'rounded-md border border-white/15 px-3 py-2 disabled:opacity-40';
// Champs compacts : même fond sombre que la Configuration Atlas (texte lisible).
const control = 'rounded-md border border-white/15 bg-slate px-3 py-2 disabled:opacity-40';

export function HomeCinemaSettings({ onLogout }: { onLogout: () => void }) {
  const [app, setApp] = useState<CinemaApp>('');
  const [device, setDevice] = useState<'phone' | 'tv'>('tv');
  const loadVersion = useRef(0);
  const [config, setConfig] = useState<CinemaSettings | null>(null);
  const [active, setActive] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [tmdbId, setTmdbId] = useState('');
  const [tmdbConfigured, setTmdbConfigured] = useState<boolean | null>(null);
  const [kind, setKind] = useState<'movie' | 'tv'>('movie');

  function fail(error: unknown) {
    if (error instanceof ApiError && error.status === 401) onLogout();
    else setMessage(error instanceof Error ? error.message : 'Erreur réseau.');
  }
  function load() {
    const version = ++loadVersion.current;
    setBusy(true);
    setConfig(null);
    setMessage('');
    homeCinemaApi.get(app).then(value => {
      if (version === loadVersion.current) { setConfig(value); setDirty(false); setActive(0); }
    }).catch(error => {
      if (version === loadVersion.current) fail(error);
    }).finally(() => { if (version === loadVersion.current) setBusy(false); });
  }
  useEffect(() => {
    load();
    return () => { loadVersion.current++; };
  }, [app]);
  useEffect(() => {
    let current = true;
    homeCinemaApi.tmdbStatus(app)
      .then(({ configured }) => { if (current) setTmdbConfigured(configured === true); })
      .catch(() => { if (current) setTmdbConfigured(null); });
    return () => { current = false; };
  }, [app]);
  function change(next: CinemaSettings) { setConfig(next); setDirty(true); setMessage(''); }
  if (!config) return <section className="mb-6">
    <h2 className="font-semibold">Carrousel cinéma</h2>
    <p role="status">{busy ? 'Chargement…' : message}</p>
    {!busy && <button className={button} type="button" onClick={load}>Réessayer</button>}
  </section>;
  const slide = config.slides[active];
  function update(values: Partial<CinemaSlide>) {
    if (!config || config.slides[active]?.tmdb) return;
    change({ ...config, slides: config.slides.map((s, i) => i === active ? { ...s, ...values } : s) });
  }
  function move(delta: number) {
    if (!config) return;
    const index = active + delta;
    if (index < 0 || index >= config.slides.length) return;
    const slides = [...config.slides];
    [slides[active], slides[index]] = [slides[index], slides[active]];
    change({ ...config, slides }); setActive(index);
  }
  function append(item: CinemaSlide) {
    if (!config || config.slides.length >= 10) return;
    change({ ...config, slides: [...config.slides, item] });
    setActive(config.slides.length);
  }
  const image = slide?.tmdb ? (device === 'phone' ? slide.tmdb.phoneImage : slide.tmdb.tvImage) : slide?.image;
  const preview = image && /^https:\/\/[^\s]+\.(?:png|webp|avif|jpe?g)$/i.test(image)
    ? image : undefined;

  return <section aria-labelledby="cinema-title" className="mb-8 rounded-xl border border-white/15 p-4">
    <h2 id="cinema-title" className="text-xl font-semibold">Carrousel cinéma</h2>
    <p className="mb-4 text-sm">Les réglages de chaque application sont séparés. Les visuels ne donnent pas accès aux films.</p>
    <label className="mb-4 block">Application
      <select aria-label="Application" className={field} value={app} disabled={busy || dirty}
        onChange={(e) => setApp(e.target.value as CinemaApp)}>
        <option value="">Éditions TV existantes</option>
        <option value="com.manzilionellm.tvking.emotionreview3">Emotion TV — essai 3</option>
      </select>
    </label>
    {dirty && <button type="button" className={button + ' mb-4'} disabled={busy} onClick={load}>Annuler les modifications</button>}
    <form onSubmit={async (event) => {
      event.preventDefault();
      setBusy(true); setMessage('');
      try {
        setConfig(await homeCinemaApi.save(config, app)); setDirty(false); setMessage('Réglages enregistrés.');
      } catch (error) { fail(error); } finally { setBusy(false); }
    }}>
      <fieldset disabled={busy} className="space-y-4">
      <div className="flex flex-wrap items-center gap-4">
        <label><input type="checkbox" checked={config.enabled} onChange={(e) => change({ ...config, enabled: e.target.checked })} /> Activer pour cette application</label>
        <label>Durée par image <input className={control + ' w-20'} type="number" min={4} max={30} required value={config.seconds || ''} onChange={(e) => change({ ...config, seconds: Number(e.target.value) })} /> s</label>
      </div>
      <label className="block">Format de prévisualisation
        <select className={control} aria-label="Format de prévisualisation" value={device}
          onChange={(e) => setDevice(e.target.value === 'phone' ? 'phone' : 'tv')}>
          <option value="tv">Android TV</option><option value="phone">Téléphone</option>
        </select>
      </label>
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="relative flex aspect-video items-end overflow-hidden rounded-xl bg-black">
          {preview && <img key={preview} src={preview} alt="" referrerPolicy="no-referrer" className="absolute inset-0 h-full w-full object-cover" onError={(e) => { e.currentTarget.hidden = true; }} />}
          <div className="relative w-full bg-gradient-to-t from-black via-black/80 to-transparent p-5 pt-12 text-white">
            <div className="text-xl font-semibold">{slide?.title || 'Aperçu de l’accueil'}</div>
            <div>{slide?.details}{slide?.rating != null && ` · ★ ${slide.rating}/10`}</div>
          </div>
        </div>
        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            {config.slides.map((_, i) => <button key={i} type="button" aria-pressed={i === active} className={button} onClick={() => setActive(i)}>{i + 1}</button>)}
            <button type="button" className={button} disabled={config.slides.length >= 10} onClick={() => append(emptySlide())}>Ajouter un visuel</button>
          </div>
          {slide && <>
            {slide.tmdb && <p className="text-sm">Référence TMDB · {slide.tmdb.kind === 'movie' ? 'Film' : 'Série'} · ID {slide.tmdb.id}. Métadonnées en lecture seule.</p>}
            <label className="block">Titre<input className={field} required readOnly={!!slide.tmdb} maxLength={120} value={slide.title} onChange={(e) => update({ title: e.target.value })} /></label>
            <label className="block">Image autorisée (lien HTTPS)<input className={field} required readOnly={!!slide.tmdb} type="url" maxLength={1000} value={slide.image} onChange={(e) => update({ image: e.target.value })} /></label>
            <label className="block">Année, genre et durée<input className={field} readOnly={!!slide.tmdb} maxLength={160} value={slide.details} onChange={(e) => update({ details: e.target.value })} /></label>
            <label className="block">Note facultative /10<input className={field} type="number" min={0} max={10} step="any" readOnly={!!slide.tmdb} value={slide.rating ?? ''} onChange={(e) => update({ rating: e.target.value === '' ? null : Number(e.target.value) })} /></label>
            <div className="flex flex-wrap gap-2">
              <button type="button" className={button} disabled={active === 0} onClick={() => move(-1)}>Monter</button>
              <button type="button" className={button} disabled={active >= config.slides.length - 1} onClick={() => move(1)}>Descendre</button>
              <button type="button" className={button} onClick={() => { change({ ...config, slides: config.slides.filter((_, i) => i !== active) }); setActive(Math.max(0, active - 1)); }}>Retirer</button>
            </div>
          </>}
        </div>
      </div>
      <details open>
        <summary>Importer une référence TMDB</summary>
        <p role="status" className="my-1 text-sm">
          {tmdbConfigured === true ? 'TMDB configuré côté serveur. Un import valide la connexion.'
            : tmdbConfigured === false ? 'Import TMDB désactivé sur ce serveur.'
            : 'État TMDB non vérifié.'}
        </p>
        <p className="text-sm">Disponible seulement après autorisation commerciale, configuration serveur et ajout des crédits dans les applications.</p>
        <div className="my-2 flex flex-wrap items-end gap-2">
          <label>Type <select className={control} value={kind} onChange={(e) => setKind(e.target.value === 'tv' ? 'tv' : 'movie')}><option value="movie">Film</option><option value="tv">Série</option></select></label>
          <label>ID TMDB <input className={control + ' w-28'} value={tmdbId} inputMode="numeric" onChange={(e) => setTmdbId(e.target.value)} /></label>
          <button type="button" disabled={tmdbConfigured !== true || !/^[1-9][0-9]{0,8}$/.test(tmdbId) || config.slides.length >= 10} className={button} onClick={async () => {
            setBusy(true); setMessage('');
            try { append(await homeCinemaApi.tmdb(tmdbId, kind, app)); setTmdbId(''); }
            catch (error) { fail(error); } finally { setBusy(false); }
          }}>Importer</button>
        </div>
      </details>
      <button className={button + ' bg-accent font-semibold text-black'} type="submit" disabled={!dirty}>Enregistrer le carrousel</button>
      </fieldset>
      <p role="status" className="mt-2 text-sm">{message}</p>
    </form>
  </section>;
}
