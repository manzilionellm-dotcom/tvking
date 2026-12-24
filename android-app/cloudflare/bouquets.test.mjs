// Exports synthétiques en mémoire, sans flux ni appel externe.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { preview, apply } from './bouquets.mjs';

const now = 1800000000000;
const scope = { family: 'fixture', profile: 'child' };
const selection = { countries: [], languages: [], categories: [], favorites: [] };
const current = { ...scope, revision: 3, selection };
const draft = { ...current, selection: { ...selection, favorites: ['A#two'] } };
const channel = (external_id, changes = {}) => ({
  source:'A', external_id, name:'Fixture ' + external_id, category:'Kids', country:'FR', language:'fr',
  authorized:true, min_age:6, health:{ok:true,ts:now-1000}, ...changes,
});
function catalogue(channels) {
  return { ...scope, max_age:10, categories:['Kids','News'], channels, epg:[] };
}
test('Tri, favoris, guide et classement. Seules les références explicites sont associées', () => {
  const cat = catalogue([channel('one'),channel('two',{epg_id:'guide'}), channel('three',{country:'BE',language:'nl'})]);
  cat.epg = [{source:'A',channel_id:'guide',start_time:now-1000,stop_time:now+2000}];
  const snapshot = structuredClone(cat);
  const p = preview(cat,current,draft,now);
  assert.deepEqual(p.view.items.map(i=>i.key), ['A#two','A#three','A#one']);
  assert.equal(p.view.items[0].guide,'guide');
  assert.equal(p.view.items[1].guide,null);
  assert.deepEqual(p.view.emptyCategories,['News']);
  assert.deepEqual(cat,snapshot);
  const filtered = preview(cat,current,{...draft,selection:{...selection,countries:['BE'],languages:['nl']}},now);
  assert.deepEqual(filtered.view.items.map(i=>i.key),['A#three']);
});
test('Refus parental et autorisation avant favoris, sondes anciennes, futures ou manquantes exclues', () => {
  const cat = catalogue([
    channel('two',{min_age:16}),channel('blocked',{authorized:false}),channel('unknown',{min_age:null}),
    channel('old',{health:{ok:true,ts:now-21600001}}), channel('future',{health:{ok:true,ts:now+1}}),
    channel('no',{health:{ok:false,ts:now}}), channel('missing',{health:null}),
  ]);
  const {view} = preview(cat,current,draft,now);
  assert.equal(view.items.length,0);
  assert.equal(view.rejected.parental,2);
  assert.equal(view.rejected.unauthorized,1);
  assert.equal(view.rejected.unverified,3);
  assert.equal(view.rejected.unavailable,1);
  assert.ok(!JSON.stringify(view).includes('Fixture'));
});
test('Doublons, conflits de classification et deux sources partageant un identifiant', () => {
  const cat = catalogue([channel('one'),channel('one'),channel('one',{source:'B'}),
    channel('two'),channel('two',{min_age:18})]);
  const {view} = preview(cat,current,draft,now);
  assert.deepEqual(view.items.map(c=>c.key), ['A#one','B#one']);
  assert.equal(view.rejected.duplicate,1);
  assert.equal(view.rejected.conflict,2);
});
test('Prévisualisation puis application et restauration, nouvelle révision à chaque étape', () => {
  const cat = catalogue([channel('one'),channel('two')]);
  const p = preview(cat,current,draft,now);
  const next = apply(cat,current,p,now);
  assert.equal(next.revision,4);
  assert.deepEqual(next.previous,current.selection);
  assert.deepEqual(next.selection,draft.selection);
  const restore = preview(cat,next,null,now,'restore');
  const previous = apply(cat,next,restore,now);
  assert.equal(previous.revision,5);
  assert.deepEqual(previous.selection,current.selection);
  assert.throws(()=>apply(cat,next,p,now),/conflict/);
  assert.throws(()=>apply(cat,current,p,now+900001),/expired/);
  assert.throws(()=>apply(cat,current,{...p,view:{}},now),/conflict/);
  assert.throws(()=>preview(cat,current,null,now,'restore'),/missing/);
});
test('Toute modification des droits ou de la disponibilité impose une nouvelle prévisualisation', () => {
  const cat = catalogue([channel('two',{health:{ok:true,ts:now-21600000}})]);
  const p = preview(cat,current,draft,now);
  assert.throws(()=>apply(cat,current,p,now+1),/conflict/);
  cat.channels[0].authorized=false;
  assert.throws(()=>apply(cat,current,p,now),/conflict/);
});
test('Les préférences d’un appareil du même profil restent soumises au catalogue de destination', () => {
  const cat = catalogue([channel('one'),channel('two',{min_age:16})]);
  const remote = {...draft,revision:8};
  assert.throws(()=>preview(cat,current,remote,now),/conflict/);
  const plan=preview(cat,current,remote,now,'sync');
  assert.deepEqual(plan.view.items.map(i=>i.key), ['A#one']);
  assert.equal(apply(cat,current,plan,now).revision,9);
  for (const change of [{family:'other'},{profile:'other'}]) {
    assert.throws(()=>preview(cat,current,{...remote,...change},now,'sync'),/scope/);
  }
  assert.throws(()=>preview(cat,current,{...remote,revision:1},now,'sync'),/conflict/);
});
test('Format strict, aucune URL, aucun secret, aucun réglage parental dans les préférences', () => {
  const cat=catalogue([channel('one')]);
  assert.throws(()=>preview(cat,current,{...draft,max_age:18},now),/invalid/);
  assert.throws(()=>preview({...cat,max_age:undefined},current,draft,now),/invalid/);
  assert.throws(()=>preview(catalogue([channel('one',{stream_url:'redacted'})]),current,draft,now),/invalid/);
  assert.throws(()=>preview(catalogue([channel('one',{name:'https://fixture.invalid'})]),current,draft,now),/invalid/);
  assert.throws(()=>preview(cat,current,{...draft,selection:{...selection,favorites:['invalid']}},now),/invalid/);
});
test('CLI locale, export neuf uniquement. Les entrées restent intactes',t=>{
  const dir=mkdtempSync(join(tmpdir(),'atlas-bouquets-'));
  t.after(()=>rmSync(dir,{recursive:true,force:true}));
  const [cat,old,proposal,plan,next] = ['catalog','current','draft','plan','next'].map(n=>join(dir,n+'.json'));
  for(const [path,data] of [[cat,catalogue([])],[old,current],[proposal,draft]]) writeFileSync(path,JSON.stringify(data));
  const run = (...args) => spawnSync(process.execPath,[fileURLToPath(new URL('./bouquets.mjs',import.meta.url)),...args]);
  assert.equal(run('preview',cat,old,proposal,plan).status,0);
  assert.equal(run('apply',cat,old,plan,next).status,0);
  assert.notEqual(run('apply',cat,old,plan,cat).status,0);
  assert.deepEqual(JSON.parse(readFileSync(next)),{...draft,revision:4,previous:selection});
  assert.equal(readFileSync(cat,'utf8'),JSON.stringify(catalogue([])));
  assert.equal(readFileSync(old,'utf8'),JSON.stringify(current));
});
