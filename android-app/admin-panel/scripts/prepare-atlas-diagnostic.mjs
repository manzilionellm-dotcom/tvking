// Adaptateur hors ligne pour la construction statique Vercel. Arrêt si le
// bundle ou ses points de montage ont changé. Aucun remplacement sur place.
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import ts from 'typescript';

const [input, output] = process.argv.slice(2);
const js = await readFile(input, 'utf8');
// Export examiné et même export après le seul adaptateur des incidents.
if (
  ![
    'a9405e11c2a07cba0a4d4228c693c361e8ccf482cc18d98a8dd97b65d3fd9957',
    'ee6f335feae144dbac0ea33a2eb6ded2c1fc4f4295d357a9105addc615c1dc91',
  ].includes(createHash('sha256').update(js).digest('hex'))
) {
  throw Error('Vérifier la révision du panel');
}
const code = (await readFile(new URL('../src/pages/Diagnostic.tsx', import.meta.url), 'utf8'))
  .replace(/^import .+;$/gm, '')
  .replace(/^export /gm, '');
const compiled = ts.transpileModule(code, {
  fileName: 'Diagnostic.tsx',
  compilerOptions: {
    jsx: ts.JsxEmit.React,
    jsxFactory: 'React.createElement',
    jsxFragmentFactory: 'React.Fragment',
    target: ts.ScriptTarget.ES2020,
    module: ts.ModuleKind.None,
  },
}).outputText;
const component = `const AtlasDiagnostic=(()=>{
  const React=d, {useState,useRef,useEffect}=React, getCurrentUser=re, request=O, ApiError=D;
  ${compiled}
  return Diagnostic;
})();\n`;
const page = 'function nj({onLogout:e})';
const hook = 'children:"Afficher"})]}),p&&s.jsx("div",{className:"mb-4 max-w-3xl';
if (js.split(page).length !== 2 || js.split(hook).length !== 2) throw Error('Point de montage ambigu');
// Le suivi des listes et la fiche doivent distinguer un enregistrement
// d’un import confirmé. Réutiliser la même fonction que dans les sources.
const delivery = await readFile(new URL('../src/lib/delivery.ts', import.meta.url), 'utf8');
const marker = 'export function deliveryStatus(';
const start = js.indexOf('function Zs(');
const end = js.indexOf('function ', start + 10);
if (delivery.split(marker).length !== 2 || start < 0 || !js.slice(start, end).includes('Elle appliquera'))
  throw Error('Vérifier le suivi des envois');
const status = ts.transpileModule('function Zs(' + delivery.split(marker)[1], {
  compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None },
}).outputText;
const result = (js.slice(0, start) + status + js.slice(end))
  .replace(page, () => component + page)
  .replace(hook, () => hook.replace('p&&', 's.jsx(AtlasDiagnostic,{onLogout:e}),p&&'));
if (
  ts.createSourceFile('panel.js', result, ts.ScriptTarget.Latest, false, ts.ScriptKind.JS).parseDiagnostics
    .length
) {
  throw Error('Construction invalide');
}
await writeFile(output, result, { flag: 'wx', mode: 0o600 });
