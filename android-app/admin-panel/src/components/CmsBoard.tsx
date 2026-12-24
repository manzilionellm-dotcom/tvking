import { useState, useMemo, useRef, useEffect } from 'react';
import { type Snapshot, type Lang, type Line, MAX_BYTES, currentDay, parseSnapshot, dateLabel, shortDate, journalSummary,
  totals, active, gap, normalize, kindName, sources, languages, draft } from '../lib/cms8k';
import './cms-board.css';

type Contact={id:string;label:string;hint:string};
type Lookup=(q:string, signal:AbortSignal)=>Promise<Contact[]>;
type Tracking={done?:boolean;client?:Contact;app?:string;bouquet?:string;lang?:Lang};
type Tab='Vue d’ensemble'|'Lignes'|'Bouquets'|'Journal';
type Filter='Toutes'|'Actives'|'En ligne'|'À échéance'|'À traiter'|'Essais actifs'|'Expirées'|'Désactivées'|'Traitées';
const tabs:Tab[]=['Vue d’ensemble','Lignes','Bouquets','Journal'];
const filters:Filter[]=['Toutes','Actives','En ligne','À échéance','À traiter','Essais actifs','Expirées','Désactivées','Traitées'];
const icons={
  clock:'M12 7v5l3 2 M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0',
  signal:'M3 9a14 14 0 0 1 18 0M6 13a9 9 0 0 1 12 0M9 17a5 5 0 0 1 6 0M12 20h.01',
  screen:'M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M9 21h6M12 18v3',
  coin:'M21 7a9 4 0 1 1-18 0 9 4 0 1 1 18 0M3 7v10a9 4 0 0 0 18 0V7M3 12a9 4 0 0 0 18 0',
  down:'M12 3v12M7 10l5 5 5-5M4 16v4h16v-4',up:'M12 16V4M7 9l5-5 5 5M4 16v4h16v-4',
  lock:'M7 10V7a5 5 0 1 1 10 0v3M5 10h14v11H5zM12 14v3',next:'M9 5l7 7-7 7',
  search:'M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0m-2 6 6 6', close:'M6 6l12 12M6 18 18 6',
  copy:'M9 8h11v13H9zM5 16H3V3h11v2',layers:'m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  done:'M5 12l4 4 10-10', out:'M8 5H4v15h15v-4M12 12 21 3M14 3h7v7',
};
function Icon({name,size=17}:{name:keyof typeof icons;size?:number}) {
  return <svg width={size} height={size} fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" viewBox="0 0 24 24" aria-hidden="true"><path d={icons[name]}/></svg>;
}
const suffix=(l:Line)=>l.end?'••'+l.end:'—';
const stateName={active:'Active',expired:'Expirée',soon:'Fin proche',disabled:'Désactivée'};
function exportSnapshot(s:Snapshot) {
  const blob=URL.createObjectURL(new Blob([JSON.stringify(s)],{type:'application/json'}));
  const a=document.createElement('a');a.href=blob;a.download='Atlas-CMS-8K-'+s.date+'.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(blob),10000);
}
function useStockholmDay() {
  const [day, setDay] = useState(currentDay);
  useEffect(() => {
    const refresh = () => setDay(currentDay());
    const timer = window.setInterval(refresh, 60_000);
    document.addEventListener('visibilitychange', refresh);
    window.addEventListener('focus', refresh);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refresh);
      window.removeEventListener('focus', refresh);
    };
  }, []);
  return day;
}

// Certains lecteurs mobiles n’exposent pas File.text().
function readSnapshot(file: File): Promise<string> {
  if (typeof file.text === 'function') return file.text();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = reader.onabort = () => reject(new Error('Lecture impossible'));
    reader.readAsText(file, 'UTF-8');
  });
}

type BoardProps = { initial: Snapshot; demo: true; lookup?: never } |
  { initial?: Snapshot; demo?: false; lookup?: Lookup };
export function CmsBoard({initial,lookup,demo=false}:BoardProps) {
  const [s,setS]=useState<Snapshot|undefined>(initial);
  const day = useStockholmDay();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [version,setVersion]=useState(0);
  const input=useRef<HTMLInputElement>(null);
  const open=()=>input.current?.click();
  async function load(file?:File) {
    if(!file || busy) return;
    setBusy(true);setError('');
    try {
      if(file.size>MAX_BYTES) {
        setError('Import refusé. Le fichier dépasse 5 Mo. Réduis le nombre de pages du journal à l’export.');
        return;
      }
      const next=parseSnapshot(await readSnapshot(file));
      if(s && !window.confirm('Remplacer le relevé et effacer les associations et le suivi de cette session ?')) return;
      setS(next); setVersion(v=>v+1);
    } catch {setError('Import refusé. Sélectionnez un JSON Atlas CMS-8K valide, sans champs supplémentaires. Le maximum est de 5 Mo.')}
    finally {setBusy(false)}
  }
  return <section className="cms8" lang="fr" dir="ltr">
    {!demo&&<input ref={input} hidden type="file" accept=".json,application/json" aria-label="Fichier de relevé"
      onChange={e=>{void load(e.target.files?.[0]);e.target.value=''}}/>}
    <div className="cm-top">
      <div className="cm-brand"><span className="cm-mark"><svg viewBox="0 0 40 40" width="36" height="36" aria-hidden="true">
        <path fill="currentColor" d="M2 33 18 5h5L7 33zm10 0L25 11 38 33H21l3-5h5l-4-7-7 12z"/></svg></span>
        <div><strong>ATLAS <span>/</span> CMS-8K</strong><small>{s?'Relevé du '+dateLabel(s.date,true):'Espace privé'}{s?' · Lecture seule':''}</small></div>
      </div>
      {demo?<span className="cm-tag soon">Données fictives · Démonstration</span>:<div className="cm-row">
        {s&&<button className="cm-btn" onClick={()=>exportSnapshot(s)} title="Exporter uniquement le relevé CMS, sans le suivi de session"><Icon name="down"/>Exporter JSON</button>}
        <button className="cm-btn primary" disabled={busy} onClick={open}><Icon name="up"/>{busy?'Lecture…':'Importer'}</button>
      </div>}
    </div>
    {error&&<div className="cm-warning" role="alert">{error}</div>}
    {s && s.date!==day&&<div className="cm-warning">Relevé daté du {dateLabel(s.date,true)}. Vérifie les échéances dans le CMS avant de contacter un client.</div>}
    {s?<Board key={version} s={s} demo={demo} lookup={lookup} stale={s.date!==day}/>:<div className="cm-box cm-start"><Icon name="lock" size={38}/>
      <h2>Ouvrir un relevé privé</h2>
      <p>Choisis le JSON de l’outil d’export CMS-8K ou celui du tableau de bord hors ligne. Tu pourras vérifier les échéances et associer les lignes aux fiches Atlas.</p>
      <button className="cm-btn primary" disabled={busy} onClick={open}>Choisir le relevé JSON</button>
      <small>Le relevé reste dans la mémoire de cet onglet. Aucun mot de passe ni clé API à saisir.</small></div>}
  </section>;
}

function Board({s,lookup,stale,demo}:{s:Snapshot;lookup?:Lookup;stale:boolean;demo:boolean}) {
  const {valid,due,expired,disabled,online,today}=useMemo(()=>totals(s),[s]);
  const [tab,setTab]=useState<Tab>(tabs[0]);
  const [filter,setFilter]=useState<Filter>('Toutes');
  const [system,setSystem]=useState('');
  const [search,setSearch]=useState('');
  const [page,setPage]=useState(0);
  const [selected,select]=useState<Line>();
  const [tracking,setTracking]=useState<Record<string,Tracking>>({});
  const [copied,setCopied]=useState('');
  const [event,setEvent]=useState('');
  const [from,setFrom]=useState('');
  const [until,setUntil]=useState('');
  const hasChanges = Object.values(tracking).some(t => t.client || t.app || t.bouquet || t.done || (t.lang && t.lang!=='fr'));
  useEffect(() => {
    if (!hasChanges || demo) return;
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = true;
    }
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [hasChanges,demo]);
  function go(t:Tab,f:Filter='Toutes') {
    setFrom('');setUntil('');
    setTab(t);setSearch('');setFilter(f);setPage(0);setSystem('');setEvent('');setCopied('');
  }
  const done=(l:Line)=>!!tracking[l.ref]?.done;
  const isDue=new Set(due.map(l=>l.ref));
  const pending=due.filter(l=>!done(l));
  const controls:Record<Filter,(l:Line)=>boolean>={
    'Toutes':()=>true,'Actives':active,'En ligne':l=>l.online,'À échéance':l=>isDue.has(l.ref),
    'À traiter':l=>isDue.has(l.ref)&&!done(l),
    'Essais actifs':l=>active(l)&&l.event==='Demo','Expirées':l=>l.status==='expired',
    'Désactivées':l=>l.status==='disabled','Traitées':done,
  };
  const query=normalize(search);
  const lines=tab!=='Lignes'?[]:s.lines.filter(l=>(!system||system===l.system) && controls[filter](l) &&
    normalize([l.ref,l.end,l.system,l.expires,l.created,tracking[l.ref]?.client?.label,tracking[l.ref]?.app,tracking[l.ref]?.bouquet].join(' ')).includes(query))
    .sort((a,b)=>Number(active(b))-Number(active(a))||(active(a)?a.expires.localeCompare(b.expires):b.expires.localeCompare(a.expires)));
  const bouquets=tab!=='Bouquets'?[]:s.bouquets.filter(b=>normalize(b).includes(query));
  const ordered=useMemo(()=>s.operations.slice().sort((a,b)=>b.date.localeCompare(a.date)),[s]);
  const invalidRange=Boolean(from&&until&&from>until);
  const events=useMemo(()=>tab!=='Journal'?[]:ordered.filter(o=>
    (!event||o.event===event)&&(!system||o.system===system)&&(!from||o.date>=from)&&(!until||o.date<=until)),
    [tab, ordered, event, system, from, until]);
  const {total,missing}=journalSummary(events);
  const size=12;
  const count=tab==='Lignes'?lines.length:tab==='Bouquets'?bouquets.length:events.length;
  const max=Math.max(0,Math.ceil(count/size)-1);
  const p=Math.min(page,max);
  const start=p*size;
  const dueTrials=pending.filter(l=>l.event==='Demo').length;
  function rows(list:Line[]) {
    return <div className="cm-table">
      <div className="cm-line cm-th"><span>Ligne</span><span>Dernière opération</span><span>Échéance</span><span>État</span><span/></div>
      {list.map(l=>{
        const d=gap(s.date,l.expires);
        const t=tracking[l.ref];
        return <button className="cm-line" key={l.ref} onClick={()=>select(l)} aria-label={'Détails '+l.ref}>
          <span><b>{l.ref} <em>{suffix(l)}</em></b><small>{t?.client?.label||l.system}{l.online?' · En ligne':''}</small></span>
          <span className="cm-kind">{kindName[l.event]}</span>
          <span><b>{dateLabel(l.expires)} {l.expires.slice(0,4)!==s.date.slice(0,4)?l.expires.slice(0,4):''}</b>
            {active(l)&&d>=0&&d<=7&&<small className={d===0?'hot':''}>{d===0?'Jour du relevé':'J−'+d}</small>}</span>
          <span><span className={'cm-tag '+l.status}>{stateName[l.status]}</span>
            {done(l)&&<small className="cm-checked"><Icon name="done" size={12}/>Traitée</small>}</span>
          <Icon name="next" size={15}/>
        </button>
      })}
    </div>;
  }
  const metrics:[keyof typeof icons,string,number|string,string,()=>void][]=[
    ['screen','Lignes actives',valid.length,'sur '+s.lines.length+' lignes',()=>go('Lignes','Actives')],
    ['signal','En ligne',online,'au moment du relevé',()=>go('Lignes','En ligne')],
    ['clock','Échéances à 7 jours',due.length,dueTrials+' essai'+(dueTrials===1?'':'s')+' à traiter',()=>go('Lignes','À échéance')],
    ['coin','Crédits disponibles',s.credits??'—','Voir le journal',()=>go('Journal')],
  ];
  return <>
    <nav className="cm-tabs" aria-label="Navigation CMS-8K">{tabs.map((t,i)=><button key={t} aria-current={tab===t?'page':undefined} onClick={()=>go(t)}>
      {t}{i>0&&<em>{[0,s.lines.length,s.bouquets.length,s.operations.length][i]}</em>}</button>)}</nav>
    {hasChanges&&<small className="cm-session" role="status">Suivi temporaire. Si tu quittes ou recharges cette page, les choix et les associations seront effacés.</small>}
    {tab==='Vue d’ensemble'?<>
      <section className="cm-metrics" aria-label="Indicateurs">{metrics.map(([icon,name,value,hint,action])=>
        <button className="cm-box cm-metric" key={name} onClick={action}>
          <span className="cm-row"><span className="cm-symbol"><Icon name={icon} size={19}/></span>{name}</span>
          <strong>{value}</strong><small>{hint}</small>
        </button>)}</section>
      <div className="cm-grid">
        <article className="cm-box cm-priority">
          <div className="cm-head"><div><h2>Échéances à suivre</h2><small>Du {dateLabel(s.date)} au {dateLabel(new Date(Date.parse(s.date)+7*86400000).toISOString().slice(0,10))} inclus</small></div>
          <button className="cm-tag soon cm-pending" onClick={()=>go('Lignes','À traiter')}>{pending.length} à traiter <Icon name="next" size={13}/></button></div>
          {pending.length?rows(pending.slice(0,8)):<p className="cm-empty">{due.length?'Toutes les échéances ont été traitées dans cet onglet.':'Aucune échéance sur cette période.'}</p>}
          {pending.length>8&&<button className="cm-more" onClick={()=>go('Lignes','À traiter')}>Voir les {pending.length} lignes à traiter <Icon name="next" size={13}/></button>}
          <button className="cm-more" onClick={()=>go('Lignes','À échéance')}>Voir toutes les échéances <Icon name="next" size={13}/></button>
        </article>
        <div className="cm-stack">
          <article className="cm-box cm-split">
            <h2>Répartition des lignes</h2>
            <div className="cm-ringrow"><div className="cm-ring"><svg viewBox="0 0 110 110" aria-hidden="true">
              {([['#59d9b6',valid.length,0],['#647caa',expired,valid.length],['#ecc285',disabled,expired+valid.length]] as const).map(([color,n,before])=>{
                const pct=n*100/(s.lines.length||1);
                return n?<circle key={color} cx="55" cy="55" r="48" stroke={color} strokeWidth="9" fill="none" pathLength="100"
                  strokeDasharray={Math.max(pct*.86,pct-.8)+' 100'} strokeDashoffset={-100*before/s.lines.length}/>:null;
              })}</svg><b>{s.lines.length}<small>Total</small></b></div>
              <div className="cm-legend">{[['Actives',valid.length],['Expirées',expired],['Désactivées',disabled]].map(([k,v])=>
                <div key={k}><i/>{k}<b>{v}</b></div>)}</div>
            </div>
            <div className="cm-sources">{sources.map(sys=><span key={sys}>{sys} <b>{s.lines.filter(l=>l.system===sys).length}</b></span>)}</div>
          </article>
          <article className="cm-box cm-split"><div className="cm-head"><h2>Activité du {dateLabel(s.date)}</h2>
            <button aria-label="Voir le journal" className="cm-icon" onClick={()=>go('Journal')}><Icon name="next"/></button></div>
            <small>Journal partiel · opérations importées uniquement</small>
            {today.length?<div className="cm-activity">{(['New','Renew','Demo'] as const).map((k,i)=><div key={k}><b>{today.filter(o=>o.event===k).length}</b><small>{['Nouveaux','Renouvelés','Essais'][i]}</small></div>)}</div>:<small>Aucune opération relevée pour cette date.</small>}
          </article>
        </div>
      </div>
    </>:<article className="cm-box cm-list">
      <div className="cm-head"><div><h2>{tab} <em>· {count}</em></h2>
        <small>{tab==='Bouquets'?'Modèles du CMS. Choisis un bouquet depuis une fiche de ligne.':tab==='Lignes'?'Ouvre une ligne pour préparer un message ou choisir un bouquet.':
          'Historique partiel'+(ordered.length?' du '+shortDate(ordered.at(-1)!.date)+' au '+shortDate(ordered[0].date):'')+'. Les montants sont en crédits.'}</small></div>
      </div>
      <div className="cm-filters">
        {tab!=='Journal'&&<label className="cm-search"><Icon name="search"/><input type="search" value={search} onChange={e=>{setSearch(e.target.value);setPage(0)}}
          placeholder={tab==='Lignes'?'Référence, suffixe, date, fiche…':'Pays, langue ou catégorie…'} aria-label="Rechercher"/></label>}
        {tab==='Lignes'&&<select aria-label="État" value={filter} onChange={e=>{setFilter(e.target.value as Filter);setPage(0)}}>{filters.map(f=><option key={f}>{f}</option>)}</select>}
        {tab==='Journal'&&<select aria-label="Type d’opération" value={event} onChange={e=>{setEvent(e.target.value);setPage(0)}}><option value="">Toutes les opérations</option>
          <option value="New">Nouveaux</option><option value="Renew">Renouvellements</option><option value="Demo">Essais</option></select>}
        {tab!=='Bouquets'&&<select aria-label="Système" value={system} onChange={e=>{setSystem(e.target.value);setPage(0)}}><option value="">Tous les systèmes</option>{sources.map(k=><option key={k}>{k}</option>)}</select>}
      </div>
      {tab==='Journal'&&<>
        <div className="cm-filters cm-period">
          <label>Du<input type="date" value={from} max={until||undefined} onChange={e=>{setFrom(e.target.value);setPage(0)}}/></label>
          <label>Au<input type="date" value={until} min={from||undefined} onChange={e=>{setUntil(e.target.value);setPage(0)}}/></label>
          <button className="cm-btn" disabled={!from&&!until&&!event&&!system} onClick={()=>go('Journal')}>Réinitialiser</button>
        </div>
        {invalidRange?<p className="cm-warning" role="alert">La date de début doit précéder ou égaler la date de fin.</p>:
          count>0&&<div className="cm-summary" role="status">
            <span>Coût connu de la sélection</span>
            <b>{missing===count?'Indisponible':total.toLocaleString('fr-FR',{maximumFractionDigits:6})+' cr.'}</b>
            {missing>0&&<small>{missing} coût{missing>1?'s inconnus exclus':' inconnu exclu'}</small>}
          </div>}
      </>}
      {invalidRange?null:count===0?<p className="cm-empty">Aucun résultat pour cette sélection.</p>:tab==='Lignes'?rows(lines.slice(start,start+size)):tab==='Bouquets'?
        <div className="cm-bouquets">{bouquets.slice(start,start+size).map((b,i)=><button key={i} title="Copier le nom" onClick={async()=>{
          try{await navigator.clipboard.writeText(b);setCopied(b)}catch{setCopied('Copie indisponible. Sélectionne le nom manuellement.')}
        }}><Icon name="layers"/><span>{b}</span><Icon name={copied===b?'done':'copy'} size={15}/></button>)}</div>:
        <div className="cm-log">{events.slice(start,start+size).map((o,i)=><div key={i}><time dateTime={o.date}>{shortDate(o.date)}</time><b>{kindName[o.event]}</b><span>{o.system}</span><b>{o.cost??'—'} cr.</b></div>)}</div>}
      {copied&&<small role="status" className="cm-footer">{copied.startsWith('Copie indisponible')?copied:'Nom copié · '+copied}</small>}
      {count>size&&<div className="cm-pager"><button className="cm-btn" disabled={!p} onClick={()=>setPage(p-1)}>Précédent</button><span>{p+1} / {max+1}</span><button className="cm-btn" disabled={p>=max} onClick={()=>setPage(p+1)}>Suivant</button></div>}
    </article>}
    {!demo&&<footer className="cm-footer"><span><Icon name="lock" size={14}/> Quitter ou recharger cette page efface le suivi. L’export JSON exclut les associations et le suivi.</span>
      <a target="_blank" rel="noreferrer" href="https://cms-8k.net/index">Ouvrir CMS-8K <Icon name="out" size={14}/></a></footer>}
    {selected&&<Details demo={demo} staleDate={stale?s.date:undefined} line={selected} t={tracking[selected.ref]||{}} lookup={lookup} close={()=>select(undefined)}
      save={patch=>setTracking(old=>({...old,[selected.ref]:{...old[selected.ref],...patch}}))} bouquets={s.bouquets}/>}
  </>;
}
function Details({line:l,t,lookup,save,close,bouquets,staleDate,demo}:{demo:boolean;staleDate?:string;line:Line;t:Tracking;lookup?:Lookup;save:(patch:Partial<Tracking>)=>void;close:()=>void;bouquets:string[]}) {
  const box=useRef<HTMLDialogElement>(null);
  const input=useRef<HTMLTextAreaElement>(null);
  const job=useRef<AbortController>();
  const [results,setResults]=useState<Contact[]>([]);
  const [notice,setNotice]=useState('');
  const [query,setQuery]=useState('');
  const [text,setText]=useState(draft(l,t.lang||'fr'));
  const [copy,setCopy]=useState('');
  const [section,setSection]=useState<'Message'|'Fiche'>('Message');
  useEffect(()=>{
    const dialog=box.current!;
    dialog.showModal();
    return ()=>{job.current?.abort();dialog.close()};
  },[]);
  async function find() {
    if(!lookup||query.trim().length<2) return;
    job.current?.abort();
    const ctl=new AbortController();job.current=ctl;
    setResults([]); setNotice('Recherche…');
    try {
      const items=await lookup(query.trim(),ctl.signal);
      if(!ctl.signal.aborted){ setResults(items);setNotice(items.length?'Sélectionne la fiche après vérification.':'Aucun client trouvé.') }
    } catch { if(!ctl.signal.aborted)setNotice('Recherche indisponible. Vérifie ta session Atlas.') }
  }
  async function copyDraft() {
    try{ await navigator.clipboard.writeText(text);setCopy('Brouillon copié. Aucun envoi.') }
    catch{input.current?.select();setCopy('Texte sélectionné. Copie-le manuellement.')}
  }
  return <dialog className="cm-modal" ref={box} onCancel={close} aria-labelledby="cm-detail-title">
    <div className="cm-head"><div><h2 id="cm-detail-title">{l.ref} · {l.system} <em>{suffix(l)}</em></h2>
      <small>{kindName[l.event]} · {stateName[l.status]}</small></div>
      <button className="cm-icon" aria-label="Fermer" onClick={close}><Icon name="close" size={22}/></button></div>
    {staleDate&&<div className="cm-warning" role="status">Relevé du {shortDate(staleDate)}. Vérifie le statut dans CMS-8K avant toute relance.</div>}
    <div className="cm-dates"><span>Création <b>{dateLabel(l.created,true)}</b></span><span>Échéance <b>{dateLabel(l.expires,true)}</b></span></div>
    <div className="cm-tabs">{(['Message','Fiche'] as const).map(k=><button key={k} aria-current={section===k?'page':undefined} onClick={()=>setSection(k)}>{k==='Message'?'Message WhatsApp':'Client et bouquet'}</button>)}</div>
    {section==='Message'?<>
      <label>Langue<select value={t.lang||'fr'} onChange={e=>{
        const lang=e.target.value as Lang;save({lang});setText(draft(l,lang));setCopy('');
      }}>{Object.entries(languages).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
      <label>Brouillon modifiable<textarea ref={input} rows={4} value={text} dir="auto" onChange={e=>{setText(e.target.value);setCopy('')}}/></label>
      <div className="cm-row"><button className="cm-btn primary" disabled={!text.trim()} onClick={copyDraft}><Icon name="copy"/>Copier</button>
        <small role="status">{copy||'Vérifie la ligne avant tout envoi.'}</small></div>
    </>:<>
      {t.client?<div className="cm-row"><b>{t.client.label} · ••{t.client.hint}</b><button className="cm-btn" onClick={()=>{save({client:undefined});setResults([]);setQuery('');setNotice('')}}>Dissocier</button></div>:
        lookup?<><label>Client Atlas · recherche manuelle<input type="search" autoComplete="off" placeholder="Nom du client" value={query} onChange={e=>{job.current?.abort();setQuery(e.target.value);setResults([]);setNotice('')}}/></label>
          <button className="cm-btn" disabled={query.trim().length<2} onClick={find}>Chercher dans Atlas</button>
          <small role="status">{notice||'Seule ta recherche est envoyée à Atlas. Les lignes restent dans cet onglet.'}</small>
          {results.map(c=><button key={c.id} className="cm-btn" onClick={()=>save({client:c})}>{c.label} · ••{c.hint}</button>)}</>:
        <small>{demo?'Données fictives. L’annuaire Atlas est déconnecté.':'La recherche des clients Atlas est disponible dans la rubrique CMS-8K du panel après import du JSON.'}</small>}
      <label>Application déclarée<select value={t.app||''} onChange={e=>save({app:e.target.value})}><option value="">Non renseignée</option>
        {['NovaTube MAX','Emotion TV','ZUNO','Autre'].map(v=><option key={v}>{v}</option>)}</select></label>
      <label>Bouquet envisagé<select value={t.bouquet||''} onChange={e=>save({bouquet:e.target.value})}><option value="">Non renseigné</option>
        {bouquets.map((v,i)=><option key={i}>{v}</option>)}</select></label>
      <small>Choix de cette session uniquement. Aucune modification du bouquet ni de la fiche client.</small>
    </>}
    <div className="cm-end"><label><input type="checkbox" checked={!!t.done} onChange={e=>save({done:e.target.checked})}/> Traitée dans cet onglet</label>
      {!demo&&<a target="_blank" rel="noreferrer" href={'https://cms-8k.net/users?t='+({M3U:'lines',E2:'e2',MAG:'mag'}[l.system])}>Liste CMS <Icon name="out" size={13}/></a>}</div>
  </dialog>;
}
