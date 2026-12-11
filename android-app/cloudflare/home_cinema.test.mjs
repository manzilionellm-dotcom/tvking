import assert from 'node:assert/strict';
import test from 'node:test';
import { createHmac } from 'node:crypto';
import worker from './worker.js';
import { cinemaConfigKey, cinemaImage, EMOTION_CINEMA_APP, lookupCinema, parseCinema, publicCinema, readCinema, saveCinema } from './home_cinema.js';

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
    return Response.json({ id: 100, backdrop_path: '/demo.jpg', title: 'Titre de test' });
  });
  assert.equal((await lookupCinema(env, '100', 'movie')).slide.image, 'https://image.tmdb.org/t/p/w780/demo.jpg');
  assert.equal(mock.mock.callCount(), 2);
  assert.deepEqual(await lookupCinema(env, '0', 'movie'), { status: 400 });
  assert.equal(mock.mock.callCount(), 2);
  origin = 'https://other.example/';
  assert.deepEqual(await lookupCinema({ ...env }, '100', 'movie'), { status: 502 });
});

function database() {
  const rows = new Map();
  return { rows, prepare(sql) {
    return { async run() {}, bind(...args) {
      return {
        async run() { if (sql.startsWith('INSERT INTO app_config')) rows.set(args[0], args[1]); },
        async first() { return rows.has(args[0]) ? { value: rows.get(args[0]) } : null; },
      };
    } };
  } };
}

const tmdbSlide = {
  title: 'Titre officiel', details: '2026 · TMDB', rating: 7.4,
  image: 'https://image.tmdb.org/t/p/w1280/scene.jpg',
  tmdb: { id: 100, kind: 'movie', backdropPath: '/scene.jpg',
    phoneImage: 'https://image.tmdb.org/t/p/w780/scene.jpg',
    tvImage: 'https://image.tmdb.org/t/p/w1280/scene.jpg' },
};

test('identités TMDB conservées et altérations rejetées', () => {
  const actual = { ...config, slides: [tmdbSlide] };
  assert.deepEqual(parseCinema(actual), actual);
  for (const tmdb of [
    { ...tmdbSlide.tmdb, id: '100' }, { ...tmdbSlide.tmdb, kind: 'person' },
    { ...tmdbSlide.tmdb, backdropPath: '/../scene.jpg' },
    { ...tmdbSlide.tmdb, phoneImage: 'https://other.example/scene.jpg' },
    { ...tmdbSlide.tmdb, tvImage: 'https://image.tmdb.org/t/p/w1280/another.jpg' },
  ]) assert.equal(parseCinema({ ...config, slides: [{ ...tmdbSlide, tmdb }] }), null);
});

test('deux clés isolées : changer Emotion conserve intégralement le réglage historique', async () => {
  const db = database();
  await saveCinema(db, config);
  const legacyBefore = db.rows.get('home_cinema.v1');
  const emotion = { ...config, enabled: false, seconds: 12, slides: [tmdbSlide] };
  await saveCinema(db, emotion, EMOTION_CINEMA_APP);
  assert.deepEqual(await readCinema(db), config);
  assert.deepEqual(await readCinema(db, EMOTION_CINEMA_APP), emotion);
  assert.equal(db.rows.get('home_cinema.v1'), legacyBefore);
  assert.equal(db.rows.size, 2);
  assert.equal(cinemaConfigKey(EMOTION_CINEMA_APP), `home_cinema.v1:${EMOTION_CINEMA_APP}`);
  for (const app of ['', 'com.manzilionellm.tvking', 'another-app', '__proto__']) {
    await assert.rejects(readCinema(db, app), /unsupported_cinema_app/);
    await assert.rejects(saveCinema(db, config, app), /unsupported_cinema_app/);
  }
  assert.equal(db.rows.size, 2);
});

test('projection téléphone/TV, brouillon masqué, application inconnue refusée', async () => {
  const db = database();
  const env = { DB: db, TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  const setting = { ...config, slides: [tmdbSlide] };
  await saveCinema(db, setting, EMOTION_CINEMA_APP);
  const phone = await publicCinema(env, { app: EMOTION_CINEMA_APP, device: 'phone' });
  const tv = await publicCinema(env, { app: EMOTION_CINEMA_APP, device: 'tv' });
  assert.equal(phone.config.slides[0].image, tmdbSlide.tmdb.phoneImage);
  assert.equal(tv.config.slides[0].image, tmdbSlide.tmdb.tvImage);
  assert.deepEqual(phone.config.slides[0].tmdb, tmdbSlide.tmdb);
  assert.equal(phone.config.applicationPackage, EMOTION_CINEMA_APP);
  assert.equal((await publicCinema(env, { app: 'other' })).status, 400);
  assert.equal((await publicCinema(env, { device: 'watch' })).status, 400);
  assert.equal((await publicCinema(env, { id: '100' })).status, 400);
  assert.equal((await publicCinema(env, { id: '100', kind: 'person' })).status, 400);
  await saveCinema(db, { ...setting, enabled: false }, EMOTION_CINEMA_APP);
  assert.deepEqual((await publicCinema(env, { app: EMOTION_CINEMA_APP, id: '100', kind: 'movie' })).config.slides, []);
  assert.equal((await readCinema(db, EMOTION_CINEMA_APP)).slides.length, 1);
});

test('lookup partagé : bon ID, bon type, formats issus de configuration, garde licence', async (t) => {
  const env = { TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  const calls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url);
    return url.endsWith('/configuration')
      ? Response.json({ images: { secure_base_url: 'https://image.tmdb.org/t/p/', backdrop_sizes: ['w300', 'w780', 'w1280', 'original'] } })
      : Response.json({ id: 100, name: 'Série officielle', backdrop_path: '/scene.jpg', vote_count: 2, vote_average: 7.43 });
  });
  const result = await lookupCinema(env, '100', 'tv');
  assert.equal(result.status, 200);
  assert.equal(result.slide.title, 'Série officielle');
  assert.equal(result.slide.rating, 7.4);
  assert.deepEqual(result.slide.tmdb, { ...tmdbSlide.tmdb, kind: 'tv' });
  assert.deepEqual(await lookupCinema(env, '100', 'tv'), result);
  assert.equal(calls.length, 2, 'même identité : requête et configuration mutualisées');
  env.TMDB_COMMERCIAL_ENABLED = 'false';
  assert.deepEqual(await lookupCinema(env, '100', 'tv'), { status: 503 });
  assert.equal(calls.length, 2, 'la garde reste active même avec le résultat en cache');
});

test('le mauvais ID ou type de réponse n’est jamais associé au film demandé', async (t) => {
  const env = { TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  let body = { id: 101, title: 'Un autre film', backdrop_path: '/scene.jpg' };
  t.mock.method(globalThis, 'fetch', async url => url.endsWith('/configuration')
    ? Response.json({ images: { secure_base_url: 'https://image.tmdb.org/t/p/', backdrop_sizes: ['w780'] } })
    : Response.json(body));
  assert.deepEqual(await lookupCinema(env, '100', 'movie'), { status: 502 });
  body = { id: 100, media_type: 'tv', title: 'Un autre type', backdrop_path: '/scene.jpg' };
  assert.deepEqual(await lookupCinema(env, '100', 'movie'), { status: 502 });
  body = { id: 100, name: 'Série à la place du film', backdrop_path: '/scene.jpg' };
  assert.deepEqual(await lookupCinema(env, '100', 'movie'), { status: 502 });
  body = { id: 100, title: 'Le bon film', backdrop_path: '/scene.jpg' };
  assert.equal((await lookupCinema(env, '100', 'movie')).slide.title, 'Le bon film', 'les erreurs ne condamnent pas Réessayer');
});

test('cache borné : 65 identités évincent la première ; configuration partagée', async (t) => {
  const env = { TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  const calls = new Map();
  t.mock.method(globalThis, 'fetch', async url => {
    calls.set(url, (calls.get(url) ?? 0) + 1);
    if (url.endsWith('/configuration')) return Response.json({ images: {
      secure_base_url: 'https://image.tmdb.org/t/p/', backdrop_sizes: ['w300'],
    } });
    const id = Number(new URL(url).pathname.split('/').at(-1));
    return Response.json({ id, title: `Film ${id}`, backdrop_path: '/scene.jpg' });
  });
  for (let id = 1; id <= 65; id++) assert.equal((await lookupCinema(env, String(id), 'movie')).status, 200);
  const first = await lookupCinema(env, '1', 'movie');
  assert.equal(first.slide.tmdb.phoneImage, 'https://image.tmdb.org/t/p/w300/scene.jpg');
  assert.equal(first.slide.tmdb.tvImage, 'https://image.tmdb.org/t/p/w300/scene.jpg');
  assert.equal(calls.get('https://api.themoviedb.org/3/movie/1?language=fr-FR'), 2);
  assert.equal(calls.get('https://api.themoviedb.org/3/configuration'), 1);
});

test('routes Atlas et publique utilisent le même scope et la même lookup sélectionnée', async (t) => {
  const secret = 'local-fixture-only';
  const db = database();
  const env = { ADMIN_SECRET: secret, DB: db, TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  const token = [{ alg: 'HS256', typ: 'JWT' }, { sub: '1', role: 'super_admin', exp: Math.floor(Date.now() / 1000) + 60 }]
    .map(x => Buffer.from(JSON.stringify(x)).toString('base64url')).join('.');
  const auth = token + '.' + createHmac('sha256', secret).update(token).digest('base64url');
  let requests = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    requests++;
    return url.endsWith('/configuration') ? Response.json({ images: {
      secure_base_url: 'https://image.tmdb.org/t/p/', backdrop_sizes: ['w780', 'w1280'],
    } }) : Response.json({ id: 100, title: 'Film sélectionné', backdrop_path: '/scene.jpg' });
  });
  const route = (path, method = 'GET', body) => worker.fetch(new Request('https://atlas.example.com' + path, {
    method, headers: { Authorization: `Bearer ${auth}` }, body: body == null ? undefined : JSON.stringify(body),
  }), env, { waitUntil() {} });
  const admin = `/api/v1/home-cinema?app=${EMOTION_CINEMA_APP}`;
  const publicPath = `/api/home-cinema?app=${EMOTION_CINEMA_APP}&device=phone`;
  await saveCinema(db, config);
  assert.equal((await route(admin, 'PUT', { ...config, enabled: false })).status, 200);
  assert.deepEqual((await (await route(publicPath + '&id=100&kind=movie')).json()).slides, []);
  assert.equal(requests, 0, 'config désactivée : aucun appel TMDB');
  assert.equal((await route(admin, 'PUT', { ...config, slides: [tmdbSlide] })).status, 200);
  const imported = await (await route(`/api/v1/home-cinema/tmdb?id=100&kind=movie&app=${EMOTION_CINEMA_APP}`)).json();
  const selected = await (await route(publicPath + '&id=100&kind=movie')).json();
  assert.equal(selected.slides[0].title, imported.title);
  assert.deepEqual(selected.slides[0].tmdb, imported.tmdb);
  assert.equal(selected.slides[0].image, imported.tmdb.phoneImage);
  assert.equal(requests, 2, 'Atlas et app réutilisent la même résolution');
  assert.deepEqual(await (await route('/api/home-cinema')).json(), config);
  assert.equal((await route('/api/v1/home-cinema?app=other', 'PUT', config)).status, 400);
  assert.equal((await route('/api/home-cinema?app=other')).status, 400);
  assert.equal((await route('/api/v1/home-cinema/tmdb-status?app=other')).status, 400);
  assert.deepEqual(await readCinema(db), config, 'aucune écriture du scope Emotion dans le réglage historique');
});


test('révocation TMDB : imports enregistrés et cache masqués, visuels manuels conservés', async (t) => {
  const db = database();
  const env = { DB: db, TMDB_COMMERCIAL_ENABLED: 'true', TMDB_READ_TOKEN: 'local-mock-token' };
  // Avant cette correction, les imports Atlas perdaient l'identité tmdb.
  // Leur hôte reste identifiable : ils doivent aussi suivre la révocation.
  const oldTmdbImport = { ...slide, image: 'https://image.tmdb.org/t/p/w780/old.jpg' };
  const mixed = { ...config, slides: [slide, tmdbSlide, oldTmdbImport] };
  await saveCinema(db, mixed);
  await saveCinema(db, mixed, EMOTION_CINEMA_APP);
  let requests = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    requests++;
    return url.endsWith('/configuration') ? Response.json({ images: {
      secure_base_url: 'https://image.tmdb.org/t/p/', backdrop_sizes: ['w780', 'w1280'],
    } }) : Response.json({ id: 100, title: 'Film sélectionné', backdrop_path: '/scene.jpg' });
  });
  const route = path => worker.fetch(new Request('https://atlas.example.com' + path), env, { waitUntil() {} });
  const paths = ['/api/home-cinema', `/api/home-cinema?app=${EMOTION_CINEMA_APP}&device=phone`];
  for (const path of paths) assert.equal((await (await route(path)).json()).slides.length, 3);
  const selected = `/api/home-cinema?app=${EMOTION_CINEMA_APP}&kind=movie&id=100`;
  assert.equal((await route(selected)).status, 200);
  assert.equal(requests, 2);
  env.TMDB_COMMERCIAL_ENABLED = 'false';
  for (const path of paths) assert.deepEqual((await (await route(path)).json()).slides, [slide]);
  assert.equal((await route(selected)).status, 503, 'aucune restitution du cache après révocation');
  assert.equal(requests, 2, 'aucun appel amont après révocation');
  assert.deepEqual(await readCinema(db), mixed, 'le brouillon historique reste intact');
  assert.deepEqual(await readCinema(db, EMOTION_CINEMA_APP), mixed, 'le brouillon Emotion reste intact');
  env.TMDB_COMMERCIAL_ENABLED = 'true';
  env.TMDB_READ_TOKEN = '';
  for (const path of paths) assert.deepEqual((await (await route(path)).json()).slides, [slide]);
  assert.equal(requests, 2);
});
