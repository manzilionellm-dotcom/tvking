import assert from 'node:assert/strict';
import test from 'node:test';
import { createHmac } from 'node:crypto';
import worker from './worker.js';
import { cinemaImage, lookupCinema, parseCinema } from './home_cinema.js';

const slide = { title: 'Une nuit de cinéma', details: '2026 · 90 min', image: 'https://images.example.com/demo.webp', rating: 7.8 };
const config = { enabled: true, seconds: 8, slides: [slide] };

test('validation et projection des seuls champs publics', () => {
  assert.deepEqual(parseCinema({ ...config, secret: 'private', slides: [{ ...slide, internal: 1 }] }), config);
  assert.equal(parseCinema({ ...config, slides: [] }), null);
  assert.equal(parseCinema({ ...config, seconds: 1 }), null);
  assert.equal(parseCinema({ ...config, slides: [{ ...slide, rating: 11 }] }), null);
  assert.equal(parseCinema({ ...config, slides: [{ ...slide, title: ' ' }] }), null);
});

test('liens HTTPS sans paramètres privés ni hôte local', () => {
  for (const url of ['http://example.org/a.jpg', 'https://u:p@example.org/a.jpg',
    'https://127.0.0.1/a.jpg', 'https://host.local/a.jpg',
    'https://example.org/a.jpg?token=private', 'https://example.org/a.svg']) {
    assert.equal(cinemaImage(url), null);
  }
  assert.equal(cinemaImage(slide.image), slide.image);
});

test('Atlas écrit, télévision lit ; une désactivation masque les brouillons', async () => {
  let saved;
  const secret = 'local-fixture-no-production';
  const env = { ADMIN_SECRET: secret, DB: {
    prepare(sql) {
      return {
        bind(...args) {
          return {
            async run() { if (sql.startsWith('INSERT INTO app_config')) saved = args[1]; },
            async first() { return sql.startsWith('SELECT value FROM app_config') && saved ? { value: saved } : null; },
          };
        },
        async run() {},
      };
    },
  } };
  const ctx = { waitUntil() {} };
  function token(role) {
    const encoded = [ { alg: 'HS256', typ: 'JWT' }, { sub: '1', role, exp: Math.floor(Date.now() / 1000) + 60 } ]
      .map(x => Buffer.from(JSON.stringify(x)).toString('base64url')).join('.');
    return encoded + '.' + createHmac('sha256', secret).update(encoded).digest('base64url');
  }
  const route = (path, method = 'GET', role, body) => worker.fetch(new Request('https://atlas.example.com' + path, {
    method, headers: role ? { Authorization: 'Bearer ' + token(role) } : {},
    body: body === undefined ? undefined : JSON.stringify(body),
  }), env, ctx);
  const admin = '/api/v1/home-cinema';
  const tv = '/api/home-cinema';
  const status = admin + '/tmdb-status';
  assert.equal((await route(status)).status, 401);
  assert.equal((await route(status, 'GET', 'reseller')).status, 403);
  assert.deepEqual(await (await route(status, 'GET', 'super_admin')).json(), { configured: false });
  env.TMDB_COMMERCIAL_ENABLED = 'true';
  env.TMDB_READ_TOKEN = 'local-mock-token';
  assert.deepEqual(await (await route(status, 'GET', 'super_admin')).json(), { configured: true });
  assert.equal((await route(admin, 'PUT', undefined, config)).status, 401);
  assert.equal((await route(admin, 'PUT', 'reseller', config)).status, 403);
  assert.equal((await route(admin, 'PUT', 'super_admin', { ...config, seconds: 0 })).status, 400);
  assert.equal((await route(admin, 'PUT', 'super_admin', config)).status, 200);
  assert.deepEqual(await (await route(tv)).json(), config);
  assert.equal((await route(tv, 'PUT', undefined, config)).status, 400);
  assert.equal((await route(admin, 'PUT', 'super_admin', { ...config, enabled: false })).status, 200);
  assert.deepEqual(await (await route(tv)).json(), { ...config, enabled: false, slides: [] });
  assert.equal((await (await route(admin, 'GET', 'super_admin')).json()).slides.length, 1);
});

test('TMDB ne contacte pas le fournisseur sans autorisation ou jeton', async () => {
  assert.deepEqual(await lookupCinema({}, '100', 'movie'), { status: 503 });
});

test('TMDB importe un fond via la configuration officielle et refuse un hôte altéré', async (t) => {
  const env = { TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  let origin = 'https://image.tmdb.org/t/p/';
  const mock = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.headers.Authorization, 'Bearer local-mock-token');
    assert.equal(options.redirect, 'error');
    if (url === 'https://api.themoviedb.org/3/configuration') {
      return Response.json({ images: { secure_base_url: origin, backdrop_sizes: ['w780', 'original'] } });
    }
    assert.equal(url, 'https://api.themoviedb.org/3/movie/100?language=fr-FR');
    return Response.json({ backdrop_path: '/demo.jpg', title: 'Titre de test' });
  });
  assert.equal((await lookupCinema(env, '100', 'movie')).slide.image, 'https://image.tmdb.org/t/p/w780/demo.jpg');
  assert.equal(mock.mock.callCount(), 2);
  assert.deepEqual(await lookupCinema(env, '0', 'movie'), { status: 400 });
  assert.equal(mock.mock.callCount(), 2);
  origin = 'https://other.example/';
  assert.deepEqual(await lookupCinema(env, '100', 'movie'), { status: 502 });
});
