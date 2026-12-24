import { describe, expect, it } from 'vitest';
import { parseSnapshot, totals, gap, type Line, type Snapshot, draft, languages, type Lang } from './cms8k';

const mock:Line={ref:'L001',end:'xx45',system:'M3U',created:'2030-01-08',expires:'2030-01-15',event:'unknown',online:true,status:'active'};
const example:Snapshot={format:'atlas-cms-v1',date:'2030-01-08',lines:[mock],bouquets:['Exemple'],credits:0,operations:[]};
const load=(s:unknown)=>parseSnapshot(JSON.stringify(s));
describe('Relevés CMS privés',()=>{
  it('ne fusionne pas deux suffixes identiques et refuse les références en double',()=>{
    const s=load({...example,lines:[mock,{...mock,ref:'L002'}]});
    expect(totals(s).valid).toHaveLength(2);
    expect(()=>load({...example,lines:[mock,mock]})).toThrow();
  });
  it('inclut le jour du relevé et J+7, écarte les expirées et désactivées',()=>{
    const rows=[mock,{...mock,ref:'L002',expires:'2030-01-08',status:'soon'},
      {...mock,ref:'L003',expires:'2030-01-16'},{...mock,ref:'L004',status:'expired',online:false},
      {...mock,ref:'L005',status:'disabled',online:false}];
    const v=totals(load({...example,lines:rows}));
    expect(v.due.map(l=>l.ref)).toEqual(['L002','L001']);
    expect([v.online,v.expired,v.disabled]).toEqual([3,1,1]);
    expect(gap('2030-03-30','2030-04-01')).toBe(2);
  });
  it('rejette date impossible, lien de connexion et champ inconnu',()=>{
    for (const bad of [{date:'2030-02-29'},{credits:-1},{bouquets:['token=test']},{bouquets:['pass=test']},
      {bouquets:['username=test']},{lines:[{...mock,end:'TOOLONG'}]},{operations:[{username:'example'}]},
      {lines:[{...mock,notes:'confidentiel'}]}]) expect(()=>load({...example,...bad})).toThrow();
  });
  it('ne présente pas un statut inconnu comme une vente',()=>{
    for(const lang of Object.keys(languages) as Lang[]) {
      const msg=draft(mock,lang);
      expect(msg).not.toContain(mock.end);
      expect(msg).not.toContain('2030');
      expect(msg).not.toEqual(draft({...mock,event:'Demo'},lang));
      expect(msg).not.toEqual(draft({...mock,event:'New'},lang));
    }
  });
});

describe('Compatibilité des exports du journal', () => {
  it('accepte le BOM, compte les octets et refuse un journal trop volumineux', () => {
    expect(parseSnapshot('\uFEFF'+JSON.stringify(example))).toEqual(example);
    const operation={date:example.date,event:'New',system:'M3U',cost:2};
    const operations=Array(10000).fill(operation);
    expect(load({...example,operations}).operations).toHaveLength(10000);
    expect(()=>load({...example,operations:[...operations,operation]})).toThrow();
    const huge=JSON.stringify({...example,operations,bouquets:Array(3000).fill('中'.repeat(160))});
    const padded=' '.repeat(5_000_000-huge.length)+huge;
    expect(()=>parseSnapshot(padded)).toThrow();
  });
});
