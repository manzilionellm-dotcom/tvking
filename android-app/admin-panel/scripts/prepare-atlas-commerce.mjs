// Adaptation hors ligne du seul JavaScript, sans toucher aux styles.
// Usage : node scripts/prepare-atlas-commerce.mjs EXPORT.js CANDIDAT.js
// On vérifie les empreintes des fonctions concernées afin de préserver les
// ajouts plus récents des autres écrans. Toutes les substitutions sont uniques.
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import ts from 'typescript';

const [input, output] = process.argv.slice(2);
if (!input || !output) throw Error('Export et sortie neuve requis');
const hash = data => createHash('sha256').update(data).digest('hex');
let js = await readFile(input, 'utf8');
for (const [name, digest] of Object.entries({
  N0: 'f8a83f23df7a5d3e6924e31163a785ff60315de25bf56842153a609f93ef7e78',
  xw: 'f9b5d087c4eba0c2bd83cca0048c2e7b1b43a4a1837576dba8026460b5ce2917',
  i1: '7595dd0e4db37d082d9cfe636fe6ab4e325b3615f009c23734096434d1ec15f6',
  jp: '47bfdff172ed5f7d2ad7b0ffdbdc0c686a2bffd5f7db8f13bd5661c529a59d19',
  l1: 'a49eda95d4dca7d8125fce6f37c748dd83b714da799c1468b1c30e93218eab6f',
})) {
  const start = js.indexOf('function ' + name + '(');
  const end = js.indexOf(name === 'N0' ? 'function wt(' : 'function ', start + 10);
  if (start < 0 || end < 0 || hash(js.slice(start,end)) !== digest) {
    throw Error('Écran incompatible, réexaminer cet export avant assemblage.');
  }
}
function replace(before, after, count = 1) {
  if (js.split(before).length !== count + 1) throw Error('Point d’intégration absent ou ambigu');
  js = js.replaceAll(before, () => after);
}

replace('Revenu 30j','Paiements confirmés (30 j)');
replace('Revenue 30d','Confirmed payments (30d)');
replace('إيراد 30 يوم','المدفوعات المؤكدة (٣٠ يومًا)');
replace('p0(n.revenue_30d_cents??0)', 'AtlasCommerce.paymentLabel(n,p0)');
for (const key of ['licenses','active_licenses','expired_licenses','expiring_7d','credit_balance']) {
  const prop = 'value:n.' + key;
  replace(prop + (['expiring_7d','credit_balance'].includes(key) ? '??0' : ''), prop + '??"—"');
}
replace('money:"les ventes"', 'money:"les licences",payments:"les paiements",credits:"les crédits"');
replace('Santé des chaînes, ventes et alertes', 'Santé des chaînes, licences et alertes');
replace('s.jsx(Ha,{children:"Abonnés"})',
  '!t.unavailable?.includes("money")&&s.jsxs(s.Fragment,{children:[s.jsx(Ha,{children:"Licences"})');
replace('Abonnés payants actifs','Actives hors essai');
replace('String(y.paidActive)','String(y.nonTrialActive??y.paidActive??"—")');
replace('Nouveaux abonnés (30 j)','Hors essai créées (30 j)');
replace('String(y.newPaid30)','String(y.nonTrialCreated30??y.newPaid30??"—")');
replace('String(y.expiring.length)', 'AtlasCommerce.expiryCount(y)');
replace('Abonnements expirés','Expirées hors essai');
replace('String(y.paidExpired)','String(y.nonTrialExpired??y.paidExpired??"—")');
replace('Nouveaux abonnés par','Licences hors essai par',4);
const note = js.match(/\["Revendeurs, 30 derniers jours [^\]]+\]/)?.[0];
if (!note) throw Error('Texte des crédits absent');
replace(note,'[AtlasCommerce.commerceNote(y)]');
replace('hint:"À relancer en priorité : un message avant la fin évite de perdre le client."',
  'hint:y.expiring7d==null?"Ancienne API, liste limitée à 200 licences hors essai.":`Dont ${y.trialsExpiring7d??"—"} essai(s). Liste et export limités à 200 lignes.`');
replace('Clients perdus (expirés depuis 30 à 180 jours)', 'Licences échues depuis 30 à 180 jours');
replace('Ils ont payé une fois et ne sont pas revenus.', 'Vérifier les autres licences du client avant toute relance.');
replace('zuno-clients-perdus.csv','licences-echues.csv');
replace('Aucun client perdu sur cette période."})','Aucune licence échue sur cette période."})]})');
const table = js.slice(js.indexOf('function jp('),js.indexOf('function o1('));
replace(table,table.replace('r.map(i=>s.jsxs("tr"', 'r.map((i,idx)=>s.jsxs("tr"').replace(']},i.mac))',']},i.mac+idx))'));
replace('lifetime:"À vie"', 'lifetime:"À vie",custom:"Personnalisée",trial:"Essai"');
replace('hw[m.plan]||m.plan', 'hw[m.plan]||Ni(m.plan)');
replace('status:m.status}', 'status:m.status,label:AtlasCommerce.licenseLabel(m)}');
replace('ah(m.expires_at)', 'AtlasCommerce.licenseDate(m,ah,ee)');

const source = await readFile(new URL('../src/lib/commerce.ts',import.meta.url), 'utf8');
const body = source.replace(/^import type .+;$/gm,'').replace(/^export /gm,'');
const compiled = ts.transpileModule(body, { compilerOptions: {
  target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None,
} }).outputText;
const candidate = 'const AtlasCommerce=(()=>{\n' + compiled +
  '\nreturn {paymentLabel,commerceNote,expiryCount,licenseLabel,licenseDate};})();\n' + js;
if (ts.createSourceFile('panel.js',candidate,ts.ScriptTarget.Latest,false,ts.ScriptKind.JS).parseDiagnostics.length) {
  throw Error('JavaScript candidat invalide');
}
await writeFile(output,candidate,{flag:'wx',mode:0o600});
console.log('SHA-256',hash(candidate));
