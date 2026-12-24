// Planificateur local de préférences. Hors du Worker, sans accès réseau,
// sans URL de flux, sans écriture sur les listes ou les réglages parentaux.
import { createHash } from 'node:crypto';
import { readFileSync, statSync, writeFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const MAX_AGE_MS = 6 * 3600000; // Durée du cache de ChannelHealthRepository.
const PREVIEW_MS = 15 * 60000;
const id = /^[\p{L}\p{M}\p{N}_.+-]{1,128}$/u;
const display = /^[\p{L}\p{M}\p{N} .,'’&+_()\[\]#•|–-]{1,180}$/u;
const country = /^[A-Z]{2}$/;
const language = /^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$/;
const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');

function check(ok, reason = 'invalid_export') {
  if (!ok) throw Error(reason);
}
function shape(row, keys) {
  check(row && typeof row === 'object' && !Array.isArray(row));
  check(Object.keys(row).every(k => keys.includes(k)));
}
function text(value, pattern) {
  check(typeof value === 'string' && value === value.trim() && pattern.test(value));
}
function list(values, max) {
  check(Array.isArray(values) && values.length <= max);
  return values;
}
function age(value) {
  check(Number.isInteger(value) && value >= 0 && value <= 18);
}
function selection(s) {
  shape(s,['countries','languages','categories','favorites']);
  for (const [k, pattern] of [['countries',country],['languages',language],['categories',display]]) {
    for (const value of list(s[k],1000)) text(value,pattern);
  }
  for (const key of list(s.favorites,20000)) {
    check(typeof key === 'string' && key.split('#').length === 2);
    for (const part of key.split('#')) text(part,id);
  }
}
function preferences(row, cat) {
  shape(row,['family','profile','revision','selection','previous']);
  check(row.profile === cat.profile && row.family === cat.family,'scope_mismatch');
  check(Number.isSafeInteger(row.revision) && row.revision >= 0 && row.revision < Number.MAX_SAFE_INTEGER);
  selection(row.selection);
  if (row.previous !== undefined) selection(row.previous);
}

// L'identifiant de chaîne seul peut désigner des flux différents selon la
// source. Toute divergence pour la même paire invalide la paire entière.
function indexChannels(rows, rejected) {
  const index = new Map();
  for (const row of list(rows,100000)) {
    shape(row,['source','external_id','name','category','country','language',
      'authorized','min_age','health','epg_id']);
    text(row.source,id);
    text(row.external_id,id);
    text(row.name,display);
    text(row.category,display);
    if (row.country != null) text(row.country,country);
    if (row.language != null) text(row.language,language);
    if (row.min_age != null) age(row.min_age);
    if (row.epg_id != null) text(row.epg_id,id);
    if (row.health != null) {
      shape(row.health,['ts','ok']);
      check(Number.isSafeInteger(row.health.ts) && row.health.ts >= 0);
      check(row.health.ok == null || typeof row.health.ok === 'boolean');
    }
    const key = row.source + '#' + row.external_id;
    if (!index.has(key)) index.set(key,{row,count:1,conflict:false});
    else {
      const first = index.get(key);
      first.count++;
      if (JSON.stringify(first.row) !== JSON.stringify(row)) first.conflict=true;
    }
  }
  for (const [key, record] of index) {
    if (record.conflict) {
      rejected.conflict += record.count;
      index.delete(key);
    } else rejected.duplicate += record.count - 1;
  }
  return index;
}

function view(cat, prefs, now) {
  const rejected = {duplicate:0,conflict:0,unauthorized:0,parental:0,unverified:0,unavailable:0,filtered:0};
  const items = [];
  const guide = new Set();
  for (const slot of list(cat.epg,250000)) {
    shape(slot,['source','channel_id','start_time','stop_time']);
    text(slot.source,id);
    text(slot.channel_id,id);
    check(Number.isSafeInteger(slot.start_time) && Number.isSafeInteger(slot.stop_time) &&
      slot.start_time >= 0 && slot.start_time < slot.stop_time);
    if (slot.start_time <= now && now < slot.stop_time) guide.add(slot.source+'#'+slot.channel_id);
  }
  const empty = new Set(list(cat.categories,10000));
  for (const category of empty) text(category,display);
  const filters = [['country',new Set(prefs.countries)],['language',new Set(prefs.languages)],
    ['category',new Set(prefs.categories)]];
  const favorites = new Set(prefs.favorites);
  for (const [key,{row}] of indexChannels(cat.channels,rejected)) {
    if (row.authorized !== true) { rejected.unauthorized++; continue; }
    // Une classification absente ou un favori ne peut contourner le plafond.
    if (row.min_age == null || row.min_age > cat.max_age) { rejected.parental++; continue; }
    const probe = row.health;
    if (probe?.ok == null || probe.ts > now || now-probe.ts > MAX_AGE_MS) { rejected.unverified++; continue; }
    if (!probe.ok) { rejected.unavailable++; continue; }
    if (filters.some(([k,allowed]) => allowed.size && !allowed.has(row[k]))) { rejected.filtered++; continue; }
    empty.delete(row.category);
    items.push({key,name:row.name,category:row.category,country:row.country ?? null,
      language:row.language ?? null,favorite:favorites.has(key),checked_at:probe.ts,
      guide:row.epg_id && guide.has(row.source+'#'+row.epg_id) ? row.epg_id : null});
  }
  const fields = ['country','language','category','name','key'];
  items.sort((a,b) => {
    if (a.favorite !== b.favorite) return a.favorite ? -1 : 1;
    for (const k of fields) {
      const cmp = (a[k] ?? '').localeCompare(b[k] ?? '', 'fr');
      if (cmp) return cmp;
    }
    return 0;
  });
  return {items,rejected,emptyCategories:[...empty].sort()};
}

// Une projection par profil. Le catalogue et sa politique parentale sont
// fournis par l'opérateur autorisé, jamais dans le fichier de préférences.
export function preview(cat, current, draft, now = Date.now(), operation = 'preview') {
  shape(cat,['family','profile','max_age','channels','categories','epg']);
  text(cat.family,id);
  text(cat.profile,id);
  age(cat.max_age);
  check(Number.isSafeInteger(now) && now > 0);
  check(['preview','restore','sync'].includes(operation));
  preferences(current,cat);
  if (operation === 'restore') {
    check(current.previous,'missing_previous');
    draft = {...current,selection:current.previous};
  }
  preferences(draft,cat);
  check(operation === 'sync' ? draft.revision > current.revision :
    draft.revision === current.revision,'revision_conflict');
  return {
    operation, at:now, base:digest(current), catalogue:digest(cat),
    draft:{family:cat.family,profile:cat.profile,revision:draft.revision,selection:draft.selection},
    view:view(cat,draft.selection,now),
  };
}

// Une empreinte détecte les changements accidentels. Elle ne remplace ni
// l'autorisation sur le catalogue ni l'authentification de l'opérateur.
export function apply(cat, current, plan, now = Date.now()) {
  check(Number.isSafeInteger(plan?.at) && now >= plan.at && now-plan.at <= PREVIEW_MS,'preview_expired');
  check(plan.base === digest(current) && plan.catalogue === digest(cat),'revision_conflict');
  const fresh = preview(cat,current,plan.draft,now,plan.operation);
  check(digest({...fresh,at:plan.at}) === digest(plan),'preview_conflict');
  return {
    ...fresh.draft, revision:fresh.draft.revision+1,
    previous:current.selection,
  };
}

function read(path) {
  const file = statSync(path);
  check(file.isFile() && file.size <= 64 * 1024 * 1024);
  return JSON.parse(readFileSync(path,'utf8'));
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const [operation,catPath,currentPath,inputPath,out,...extra] = process.argv.slice(2);
    check(out && !extra.length && ['preview','sync','restore','apply'].includes(operation));
    const cat = read(catPath), current = read(currentPath);
    check(operation !== 'restore' || inputPath === '-');
    const input = operation === 'restore' ? null : read(inputPath);
    const result = operation === 'apply' ? apply(cat,current,input)
      : preview(cat,current,input,Date.now(),operation);
    // Fichier neuf seulement. En cas d'échec l'état initial reste intact.
    writeFileSync(out, JSON.stringify(result)+'\n',{flag:'wx',mode:0o600});
  } catch (error) {
    const known = ['scope_mismatch','revision_conflict','preview_expired','preview_conflict','missing_previous'];
    console.error(known.includes(error.message) ? error.message : 'Export, arguments ou destination invalides.');
    process.exitCode = 1;
  }
}
