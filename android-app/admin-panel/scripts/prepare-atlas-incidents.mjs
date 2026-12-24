// Adaptation locale du seul écran Alertes. Entrée = export JS Vercel, sortie =
// fichier JS neuf, sans réseau, sans toucher ni à l'index ni aux feuilles de style.
// Usage après npm ci : node scripts/prepare-atlas-incidents.mjs EXPORT.js CANDIDAT.js
import { createHash } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import ts from 'typescript';

const [input, output] = process.argv.slice(2);
if (!input || !output || resolve(input) === resolve(output)) throw Error('Export et sortie neuve requis');
const hash = data => createHash('sha256').update(data).digest('hex');
const original = await readFile(input, 'utf8');
if (hash(original) !== 'a9405e11c2a07cba0a4d4228c693c361e8ccf482cc18d98a8dd97b65d3fd9957') {
  throw Error('Export différent de la version examinée. Vérifier les points d’intégration.');
}
const source = path => readFile(resolve(import.meta.dirname, '..', path), 'utf8');
const api = (await source('src/lib/api.ts')).match(/export const panelAlertsApi = [\s\S]*?\n};/);
if (!api) throw Error('Contrat introuvable');
const page = await source('src/pages/PanelAlertsPage.tsx');
const body = [api[0], page].join('\n').replace(/^import .+;$/gm, '').replace(/^export /gm, '')
  .replace(/<(\/?)button\b/g, '<$1AtlasButton');
const compiled = ts.transpileModule(body, { fileName: 'alerts.tsx', compilerOptions: {
  jsx: ts.JsxEmit.React, jsxFactory: 'd.createElement', jsxFragmentFactory: 'd.Fragment',
  target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None,
} }).outputText;
// Réutiliser le wrapper des boutons déployé, l'authentification, les contrôles
// des liens internes et le format des dates. Le reste du bundle demeure intact.
const component = `const AtlasIncidentPage = (() => {
  const {useState,useRef,useEffect,useCallback} = d;
  const AtlasButton=R, Link=be, AppLayout=ae, getCurrentUser=re, request=O, readPanelTarget=tl, formatDateTime=ee;
  ${compiled}
  return PanelAlertsPage;
})();\n`;
function once(js, from, to) {
  if (js.split(from).length !== 2) throw Error('Point d’intégration absent ou ambigu');
  return js.replace(from, () => to);
}
const start = 'function ij({onLogout:e})';
const route = 'path:"/alerts",element:s.jsx(ij,{onLogout:l})';
const candidate = once(once(original, start, component + start), route, route.replace('jsx(ij,', 'jsx(AtlasIncidentPage,'));
if (ts.createSourceFile('panel.js', candidate, ts.ScriptTarget.Latest, false, ts.ScriptKind.JS).parseDiagnostics.length) {
  throw Error('Syntaxe du candidat invalide');
}
await writeFile(output, candidate, { flag: 'wx', mode: 0o600 });
console.log('SHA-256', hash(candidate));
