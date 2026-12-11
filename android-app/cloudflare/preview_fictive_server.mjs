// =========================================================
//  Serveur LOCAL de revue : panel construit + vrai Worker sur base fictive
// =========================================================
//  Sert `admin-panel/dist` et route `/api/*` vers `worker.fetch` avec la base
//  SQLite fictive (fictive_d1.mjs). Écoute seulement 127.0.0.1. Aucune requête
//  vers la production : pas de secret réel, pas de D1 distante.
//
//  node cloudflare/preview_fictive_server.mjs <dist> <fichier.sqlite> [port]
// =========================================================
import { createServer } from 'node:http';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { extname, join, normalize } from 'node:path';
import worker from './worker.js';
import { FICTIVE_SECRET, d1, openFictiveDb } from './fictive_d1.mjs';

const [dist, dbFile, portArg] = process.argv.slice(2);
const port = Number(portArg || 4173);
const sqlite = openFictiveDb(dbFile, { seed: !existsSync(dbFile) });
const env = { ADMIN_SECRET: FICTIVE_SECRET, DB: d1(sqlite) };
const types = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.ico': 'image/x-icon', '.json': 'application/json',
};

createServer(async (req, res) => {
  try {
    const url = new URL(req.url, `http://127.0.0.1:${port}`);
    if (url.pathname.startsWith('/api/')) {
      const chunks = [];
      for await (const chunk of req) chunks.push(chunk);
      const body = chunks.length ? Buffer.concat(chunks) : undefined;
      const headers = new Headers();
      for (const [k, v] of Object.entries(req.headers)) if (typeof v === 'string') headers.set(k, v);
      const response = await worker.fetch(new Request('https://atlas.fictif.test' + url.pathname + url.search, {
        method: req.method, headers, body: ['GET', 'HEAD'].includes(req.method) ? undefined : body,
      }), env, { waitUntil() {} });
      res.writeHead(response.status, Object.fromEntries(response.headers));
      res.end(Buffer.from(await response.arrayBuffer()));
      return;
    }
    // Fichiers du panel ; toute autre route renvoie index.html (routeur React).
    let file = normalize(join(dist, url.pathname));
    if (!file.startsWith(normalize(dist)) || !existsSync(file) || statSync(file).isDirectory()) {
      file = join(dist, 'index.html');
    }
    res.writeHead(200, { 'Content-Type': types[extname(file)] || 'application/octet-stream' });
    res.end(readFileSync(file));
  } catch (error) {
    res.writeHead(500, { 'Content-Type': 'text/plain' });
    res.end('erreur locale : ' + String(error));
  }
}).listen(port, '127.0.0.1', () => console.log(`PRÊT http://127.0.0.1:${port}`));
