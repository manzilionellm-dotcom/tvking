// Adaptateur pour le panel statique servi par Vercel. Il ne faut pas republier
// l'ancien dist du dépôt qui ne contient ni l'observatoire ni les derniers tarifs.
// Usage local après npm ci : node scripts/prepare-novatube-pairing.mjs EXPORT_DIST SORTIE
// L'export doit contenir l'index et les assets effectivement servis après build.
import { readFile, writeFile, cp, mkdir } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve, join, relative } from 'node:path';
import ts from 'typescript';
import postcss from 'postcss';
import tailwind from 'tailwindcss';
import tokens from '../tailwind.config.cjs';

const root = resolve(import.meta.dirname, '..');
const [src, dest] = process.argv.slice(2);
if (!src || !dest || !relative(src, dest).startsWith('..')) throw Error('Export et sortie distincte requis');
const hash = data => createHash('sha256').update(data).digest('hex');
const read = file => readFile(join(root, file), 'utf8');
async function verified(file, expected) {
  const data = await readFile(join(src, file), 'utf8');
  if (hash(data) !== expected) throw Error('Version Atlas différente, vérifier ' + file);
  return data;
}
function replaceOnce(s, from, to) {
  if (s.split(from).length !== 2) throw Error('Point d’intégration absent ou ambigu');
  return s.replace(from, () => to);
}
const file = 'assets/index-zuno-04b01fbc041c.js';
const page = await verified('index.html', '085ab6e164090aacf534be12d0f053cd1a3cd5417028518b0f108e8d0b18a9b0');
const js = await verified(file, '59ba5ba1b91e5391c901c21484e433a933dcde8b62d4d2f6cbe7fcf328a47540');
await verified('assets/index-CQIZPY5j.css', '900e47e2df72892a0a074b7ff43a81ef9884ca7259de0327b2685d26171cd479');
// Seuls le bouton et le formulaire ajoutés reçoivent ces utilitaires.
// Éviter de modifier la cascade des autres écrans de l'export.
let source = await read('src/components/NovatubePairing.tsx');
source = replaceOnce(source, 'if (open) return <PairingForm', 'if (open) return <div id="nova-quick-pair"><PairingForm');
source = replaceOnce(source, 'onLogout={onLogout} />;', 'onLogout={onLogout} /></div>;');
source = replaceOnce(source, '<button type="button" disabled={disabled}', '<div id="nova-quick-pair"><button type="button" disabled={disabled}');
source = replaceOnce(source, '</button>\n      {children}', '</button></div>\n      {children}');
const api = (await read('src/lib/api.ts')).match(/export const novatubePairingApi = [\s\S]*?\n};/)[0];
const guard = (await read('src/lib/robust.ts')).match(/export function createSingleFlight\(\) [\s\S]*?\n}/)[0];
const body = [api, guard, source].join('\n').replace(/^import .+;$/gm, '').replace(/^export /gm, '');
const output = ts.transpileModule(body, { compilerOptions: {
  jsx: ts.JsxEmit.React, jsxFactory: 'd.createElement', jsxFragmentFactory: 'd.Fragment',
  target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None,
} }).outputText;
// Réutiliser la session, les en-têtes, le client HTTP et les composants de cet export exact.
const component = 'const NovaPairingView = (()=>{ const {useEffect,useRef,useState}=d; const request=O,ApiError=D,getCurrentUser=re,Alert=Pe;\n'
  + output + '\nreturn NovatubePairing;})();\n';
const start = 'function Nw({onLogout:e})';
const open = 'children:[s.jsx(Ce,{onSubmit:H,children:s.jsxs("fieldset",{disabled:m,';
const end = 'url:ob,code:cb})]})]})})}function hp(';
let next = replaceOnce(js, start, component + start);
next = replaceOnce(next, open, 'children:s.jsx(NovaPairingView,{disabled:m,onLogout:e,' + open);
next = replaceOnce(next, end, 'url:ob,code:cb})]})]})})})}function hp(');
const check = ts.createSourceFile('panel.js', next, ts.ScriptTarget.Latest, false, ts.ScriptKind.JS);
if (check.parseDiagnostics.length) throw Error('Erreur de syntaxe du module Atlas');
const { css } = await postcss([tailwind({ ...tokens, content: [{raw:source,extension:'tsx'}],
  important:'#nova-quick-pair', corePlugins:{preflight:false} })]).process('@tailwind utilities;', {from:undefined});
const asset = 'assets/index-pair-' + hash(next).slice(0,12) + '.js';
const style = 'assets/pair-' + hash(css).slice(0,12) + '.css';
const html = replaceOnce(replaceOnce(page, file, asset), '</head>', '<link rel="stylesheet" href="/'+style+'">\n  </head>');
await mkdir(dest);
await cp(src,dest,{recursive:true});
await writeFile(join(dest,asset),next);
await writeFile(join(dest,style),css);
await writeFile(join(dest,'index.html'),html);
