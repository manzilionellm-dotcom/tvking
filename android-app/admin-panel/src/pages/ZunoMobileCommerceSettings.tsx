import { FormEvent, useEffect, useState } from 'react';
import { ApiError, zunoMobileCommerce, type ZunoMobileCommerce, type ZunoMobilePrices } from '@/lib/api';

export function ZunoMobileCommerceSettings({ onLogout }: { onLogout: () => void }) {
  const [config, setConfig] = useState<ZunoMobileCommerce | null>(null);
  const [catalog, setCatalog] = useState<ZunoMobilePrices | null>(null);
  const [region, setRegion] = useState('');
  const [currency, setCurrency] = useState('');
  const [amount, setAmount] = useState('');
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  function fail(error: unknown) {
    if (error instanceof ApiError && error.status === 401) { onLogout(); return; }
    setMessage(error instanceof Error ? error.message : 'Service indisponible.');
  }
  useEffect(() => {
    let active = true;
    zunoMobileCommerce.get().then(value => { if (active) setConfig(value); })
      .catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, []);

  async function loadPrices() {
    setBusy(true); setMessage('');
    try { setCatalog(await zunoMobileCommerce.prices()); }
    catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function savePrice(event: FormEvent) {
    event.preventDefault();
    if (!window.confirm(`Enregistrer le tarif ${amount} ${currency} pour ${region} sur Google Play ?`)) return;
    setBusy(true); setMessage('');
    try {
      setCatalog(await zunoMobileCommerce.savePrice({ region, currency, amount: amount.trim().replace(',', '.') }));
      setMessage('Tarif enregistré sur Google Play.');
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  async function changeMode() {
    if (!config) return;
    const next = config.mode === 'free' ? 'paid' : 'free';
    if (next === 'paid' && !window.confirm('Activer l’achat unique ZUNO Mobile pour les utilisateurs des pays tarifés ?')) return;
    setBusy(true); setMessage('');
    try {
      setConfig(await zunoMobileCommerce.save(next));
      setMessage(next === 'paid' ? 'Achat unique activé.' : 'Accès gratuit activé.');
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  }

  const inputClass = 'block mt-1 w-full rounded-md border border-white/10 bg-slate px-3 py-2 text-sm';
  const buttonClass = 'rounded-md border border-accent/40 px-3 py-2 text-sm font-semibold disabled:opacity-50';
  return <section className="mb-6 max-w-3xl space-y-4 rounded-xl border border-white/10 bg-midnight p-5">
    <h2 className="text-lg font-semibold">ZUNO Mobile · Achat du lecteur</h2>
    <p className="text-sm">{config ? (config.mode === 'free' ? 'Accès gratuit' : 'Achat unique à vie') : 'Chargement du mode…'}</p>
    <div className="flex flex-wrap gap-2">
      <button type="button" className={buttonClass} disabled={!config || busy} onClick={changeMode}>
        {config?.mode === 'paid' ? 'Passer en accès gratuit' : 'Activer l’achat sur Google Play'}
      </button>
      <button type="button" className={buttonClass} disabled={!config || busy} onClick={loadPrices}>Consulter les prix Google Play</button>
    </div>
    {catalog && <>
      {catalog.prices.length > 0 ? <table className="text-sm w-full text-left"><caption className="text-left">Tarifs Google Play de ZUNO Mobile</caption>
        <thead><tr><th>Pays</th><th>Prix</th><th></th></tr></thead>
        <tbody>{catalog.prices.map(row => <tr key={row.region}><td>{row.region}</td><td>{row.amount} {row.currency}</td>
          <td><button type="button" className="underline" onClick={() => { setRegion(row.region); setCurrency(row.currency); setAmount(row.amount); }}>Modifier</button></td>
        </tr>)}</tbody></table> : <p className="text-sm">Aucun tarif disponible. Le premier tarif prépare le produit à vie dans Google Play.</p>}
      <form onSubmit={savePrice} className="space-y-3">
        <div className="grid gap-2 sm:grid-cols-3">
          <label>Pays (ex. SE)<input className={inputClass} value={region} required pattern="[A-Z]{2}" maxLength={2} onChange={e => setRegion(e.target.value.toUpperCase())} /></label>
          <label>Devise (ex. SEK)<input className={inputClass} value={currency} required pattern="[A-Z]{3}" maxLength={3} onChange={e => setCurrency(e.target.value.toUpperCase())} /></label>
          <label>Prix<input className={inputClass} value={amount} required inputMode="decimal" maxLength={14} onChange={e => setAmount(e.target.value)} /></label>
        </div>
        <button className={buttonClass} disabled={busy} type="submit">Enregistrer ce prix sur Google Play</button>
      </form>
    </>}
    {message && <p className="text-sm" role="status">{message}</p>}
  </section>;
}
