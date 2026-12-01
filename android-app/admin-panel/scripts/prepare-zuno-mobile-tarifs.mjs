// Prépare une mise à jour du seul écran Tarifs lorsque Vercel a été alimenté
// par un upload statique. Refuse tout autre bundle Atlas avant intervention.
import { readFile, writeFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { resolve, join } from 'node:path';
import ts from 'typescript';

const app = resolve(import.meta.dirname, '..');
const dest = process.argv[2];
if (!dest) throw Error('Répertoire de préparation requis');
const hash = bytes => createHash('sha1').update(bytes).digest('hex');
const configFile = await readFile(join(app, 'src/lib/api.ts'), 'utf8');
const config = configFile.slice(configFile.indexOf('export const zunoMobileCommerce = ')).replace('export const', 'const');
const componentSource = await readFile(join(app, 'src/pages/ZunoMobileCommerceSettings.tsx'), 'utf8');
const component = componentSource.replace(/^import .+;$/gm, '').replace('export function ', 'function ');
const combined = ts.transpileModule(config + '\n' + component, { compilerOptions: {
  jsx: ts.JsxEmit.React, jsxFactory: 'd.createElement', jsxFragmentFactory: 'd.Fragment', target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.None,
} }).outputText;
const prelude = 'const ZunoMobileCommerceSection = (() => { const { useState, useEffect } = d; const request = O, ApiError = D;\n' +
  combined + '\nreturn ZunoMobileCommerceSettings; })();\n';
const target = 'function h1({onLogout:e})';
const heading = 'title:"Tarifs",subtitle:"Les prix affichés dans l\'app (à vie / 1 an), l\'essai et les promos",onLogout:e,children:[';
const file = `const { readFileSync, writeFileSync } = require('node:fs');
const {createHash} = require('node:crypto');
const hash = bytes => createHash('sha1').update(bytes).digest('hex');
const sourceName='index-BQDO-IpF.js';
const source=readFileSync('dist/assets/'+sourceName,'utf8'), page=readFileSync('dist/index.html','utf8');
if(hash(source)!=='d5100eeca90b006304419459da9975e11eddd876' || hash(page)!=='ac7b651befe6432343fca4efbb81b676e725289e') throw Error('Le panel de référence a changé.');
const target=${JSON.stringify(target)},heading=${JSON.stringify(heading)};
if(source.split(target).length!==2 || source.split(heading).length!==2) throw Error('Route Tarifs ambiguë.');
const compiled=source.replace(target,()=>${JSON.stringify(prelude)}+target).replace(heading,()=>heading+'s.jsx(ZunoMobileCommerceSection,{onLogout:e}),');
const name='index-zuno-'+hash(compiled).slice(0,12)+'.js';
writeFileSync('dist/assets/'+name,compiled);
writeFileSync('dist/index.html',page.replace(sourceName,name));\n`;
await writeFile(join(dest, 'prepare-zuno-tarifs.cjs'), file);
console.log('Préparation créée avec SHA-1 ' + hash(file));
