// Le relevé n'est jamais un modèle d'écriture dans le CMS.
export type Source = 'M3U'|'MAG'|'E2';
export type EventKind = 'Demo'|'New'|'Renew';
export type Line = {
  ref: string; end: string; system: Source;
  expires: string; created: string; status: 'active'|'soon'|'expired'|'disabled';
  online: boolean; event: EventKind|'unknown';
};
export type Operation = {date: string; event: EventKind; system: Source; cost: number|null};
export type Snapshot = {
  format: 'atlas-cms-v1'; date: string; credits: number|null;
  lines: Line[]; bouquets: string[]; operations: Operation[];
};
export const MAX_BYTES = 5_000_000;
export const sources = ['M3U','MAG','E2'];
export const kinds = ['Demo','New','Renew'];
export const active = (l: Line) => l.status === 'active' || l.status === 'soon';
export const gap = (from: string, to: string) => (Date.parse(to) - Date.parse(from)) / 86400000;
export const dateLabel = (iso: string, year = false) => new Date(iso).toLocaleDateString('fr-FR', {
  timeZone:'UTC', day:'numeric', month: year ? 'long' : 'short', year: year ? 'numeric' : undefined,
});
const numericDay = new Intl.DateTimeFormat('fr-FR', { timeZone:'UTC', day:'2-digit', month:'2-digit', year:'numeric' });
export const shortDate = (iso: string) => numericDay.format(new Date(iso));
export const normalize = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim().toLowerCase();
export const kindName = {Demo:'Essai', New:'Nouveau', Renew:'Renouvellement', unknown:'À vérifier'};
const stockholm = new Intl.DateTimeFormat('sv-SE', {timeZone:'Europe/Stockholm'});
export const currentDay = () => stockholm.format(new Date());

function check(ok: unknown): asserts ok {
  if (!ok) throw new Error('Relevé invalide. Utilisez un export Atlas CMS-8K sans champs supplémentaires.');
}
function dateOk(d: unknown): d is string {
  return typeof d === 'string' && /^20\d{2}-\d\d-\d\d$/.test(d) && Number.isFinite(Date.parse(d))
    && new Date(d).toISOString().slice(0,10) === d;
}
function exact(v: unknown, fields: string[]) {
  check(v && typeof v === 'object' && !Array.isArray(v));
  check(Object.keys(v).length === fields.length && fields.every(k=>Object.hasOwn(v,k)));
}
function amount(v: unknown) {
  return v===null || (typeof v==='number' && Number.isFinite(v) && v>=0 && v<=1e9);
}
export function parseSnapshot(text: string): Snapshot {
  check(text.length <= MAX_BYTES && new Blob([text]).size <= MAX_BYTES);
  const s: Snapshot = JSON.parse(text.replace(/^\uFEFF/, ''));
  exact(s,['format','date','credits','lines','bouquets','operations']);
  check(s.format === 'atlas-cms-v1' && dateOk(s.date) && amount(s.credits));
  check(Array.isArray(s.lines) && s.lines.length <= 20000 && Array.isArray(s.bouquets) && s.bouquets.length<=3000);
  check(Array.isArray(s.operations) && s.operations.length <= 10000);
  const refs = new Set<string>();
  for (const l of s.lines) {
    exact(l,['ref','end','system','expires','created','status','online','event']);
    check(typeof l.ref==='string' && /^L\d{3,6}$/.test(l.ref) && !refs.has(l.ref));
    refs.add(l.ref);
    check(typeof l.end==='string' && /^(?:[a-zA-Z0-9]{2,4})?$/.test(l.end));
    check(sources.includes(l.system) && typeof l.online==='boolean' && dateOk(l.expires) && dateOk(l.created));
    check(['active','soon','disabled','expired'].includes(l.status) && (l.event==='unknown'||kinds.includes(l.event)));
  }
  for(const name of s.bouquets) {
    check(typeof name==='string' && name.trim() && name.length<=160 && !/[<>\u0000-\u001f]|:\/\/|api[_-]?key|password|(?:token|pass|username|authorization|secret)\s*[:=]/i.test(name));
  }
  for (const op of s.operations) {
    exact(op,['system','event','date','cost']);
    check(sources.includes(op.system) && kinds.includes(op.event) && dateOk(op.date) && amount(op.cost));
  }
  return s;
}
export function totals(s:Snapshot) {
  const valid=s.lines.filter(active);
  const due=valid.filter(l=>{const n=gap(s.date,l.expires);return n>=0 && n<=7})
    .sort((a,b)=>a.expires.localeCompare(b.expires)||a.ref.localeCompare(b.ref));
  const expired=s.lines.filter(l=>l.status==='expired').length;
  return {valid, due, expired, disabled:s.lines.length-valid.length-expired,
    online:s.lines.filter(l=>l.online).length, today:s.operations.filter(o=>o.date===s.date)};
}
export function journalSummary(entries: Operation[]) {
  // Ne pas confondre un coût inconnu avec une opération gratuite.
  let total = 0, missing = 0;
  for (const op of entries) {
    if (op.cost === null) missing++;
    else total += op.cost;
  }
  return {total, missing};
}
export const languages = {fr:'Français',en:'English',sv:'Svenska',de:'Deutsch',es:'Español',ar:'العربية'};
export type Lang = keyof typeof languages;
export function draft(l: Line, lang:Lang): string {
  const date = new Date(l.expires).toLocaleDateString(lang,{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'});
  const trial=l.event==='Demo';
  const neutral=l.event==='unknown'||l.status==='disabled';
  // Aucune affirmation sur le prix, le paiement ou une disponibilité après la date relevée.
  const messages = {
    fr: neutral ? 'Bonjour, souhaites-tu que je vérifie le statut de ton accès avec toi ?' :
      trial ? 'Bonjour, comment s’est passé ton essai prévu jusqu’au '+date+' ? As-tu besoin d’aide ?' :
      'Bonjour, la date de fin indiquée pour ton abonnement est le '+date+'. Souhaites-tu le renouveler ?',
    en: neutral ? 'Hi, would you like me to check your access status with you?' :
      trial ? 'Hi, how did your trial scheduled through '+date+' go? Do you need help?' :
      'Hi, the end date shown for your subscription is '+date+'. Would you like to renew?',
    sv: neutral ? 'Hej! Vill du att jag kontrollerar din åtkomst?' :
      trial ? 'Hej! Hur gick provperioden med slutdatum '+date+'? Behöver du hjälp?' :
      'Hej! Ditt abonnemang har slutdatum '+date+'. Vill du förnya det?',
    de: neutral ? 'Hallo, soll ich den Status deines Zugangs prüfen?' :
      trial ? 'Hallo, wie lief dein Test mit Enddatum '+date+'? Brauchst du Hilfe?' :
      'Hallo, für dein Abo ist der '+date+' als Enddatum angegeben. Möchtest du es verlängern?',
    es: neutral ? 'Hola, ¿quieres que revisemos el estado de tu acceso?' :
      trial ? 'Hola, ¿qué tal la prueba con fecha de fin del '+date+'? ¿Necesitas ayuda?' :
      'Hola, la fecha de fin indicada para tu suscripción es el '+date+'. ¿Quieres renovarla?',
    ar: neutral ? 'مرحبًا، هل ترغب في التحقق من حالة اشتراكك معي؟' :
      trial ? 'مرحبًا، كيف كانت تجربتك المقررة حتى '+date+'؟ هل تحتاج إلى مساعدة؟' :
      'مرحبًا، تاريخ انتهاء اشتراكك المسجل هو '+date+'. هل ترغب في التجديد؟',
  };
  return messages[lang];
}

