// Configuration publique, séparée des licences et des listes privées.
// L'absence de scope conserve exactement la clé utilisée avant Emotion.
const KEY = 'home_cinema.v1';
export const EMOTION_CINEMA_APP = 'com.manzilionellm.tvking.emotionreview3';
export const defaultCinema = () => ({ enabled: false, seconds: 8, slides: [] });

export function cinemaConfigKey(app) {
  if (app == null) return KEY;
  if (app === EMOTION_CINEMA_APP) return `${KEY}:${app}`;
  throw new TypeError('unsupported_cinema_app');
}

export function cinemaImage(value) {
  if (typeof value !== 'string' || value.length > 1000) return null;
  try {
    const url = new URL(value.trim());
    if (url.protocol === 'https:' && url.hostname.includes('.') &&
        !url.username && !url.password && !url.search && !url.hash &&
        !url.port && /\.(?:jpe?g|png|webp|avif)$/i.test(url.pathname) &&
        !/^(?:\d|localhost\b)|\.(?:local|internal|localhost)$/i.test(url.hostname)) return url.href;
  } catch { /* adresse invalide */ }
  return null;
}

const backdropPath = value => typeof value === 'string' && value.length <= 250 &&
  /^\/[A-Za-z0-9_-][A-Za-z0-9._-]*\.(?:jpeg|jpg|webp|png)$/i.test(value) &&
  !value.includes('..');
const validIdentity = (id, kind) => /^[1-9]\d{0,8}$/.test(String(id ?? '')) &&
  ['movie', 'tv'].includes(kind);

function parseTmdb(value) {
  if (!value || !Number.isInteger(value.id) || !validIdentity(value.id, value.kind) ||
      !backdropPath(value.backdropPath)) return null;
  const allowed = ['w300', 'w780', 'w1280'].map(size =>
    `https://image.tmdb.org/t/p/${size}${value.backdropPath}`);
  if (!allowed.includes(value.phoneImage) || !allowed.includes(value.tvImage)) return null;
  return {
    id: value.id, kind: value.kind, backdropPath: value.backdropPath,
    phoneImage: value.phoneImage, tvImage: value.tvImage,
  };
}

export function parseCinema(data) {
  if (!data || typeof data.enabled !== 'boolean' || !Number.isInteger(data.seconds) ||
      data.seconds < 4 || data.seconds > 30 || !Array.isArray(data.slides) ||
      data.slides.length > 10 || (data.enabled && data.slides.length === 0)) return null;
  const slides = [];
  for (const slide of data.slides) {
    if (!slide || typeof slide.title !== 'string' || typeof slide.details !== 'string') return null;
    const title = slide.title.trim();
    const details = slide.details.trim();
    const image = cinemaImage(slide.image);
    if (!title || title.length > 120 || details.length > 160 || !image ||
        (slide.rating !== null && (!Number.isFinite(slide.rating) || slide.rating < 0 || slide.rating > 10))) return null;
    const tmdb = slide.tmdb === undefined ? undefined : parseTmdb(slide.tmdb);
    // Refuser une identité altérée au lieu de la perdre et de présenter le
    // visuel importé comme une illustration libre sans provenance.
    if (tmdb === null || (tmdb && image !== tmdb.phoneImage && image !== tmdb.tvImage)) return null;
    slides.push({ title, details, image, rating: slide.rating, ...(tmdb ? { tmdb } : {}) });
  }
  return { enabled: data.enabled, seconds: data.seconds, slides };
}

export async function readCinema(db, app) {
  const key = cinemaConfigKey(app);
  if (!db) return defaultCinema();
  try {
    const row = await db.prepare('SELECT value FROM app_config WHERE key = ?').bind(key).first();
    return row ? parseCinema(JSON.parse(row.value)) ?? defaultCinema() : defaultCinema();
  } catch (error) {
    if (/no such table: app_config/i.test(String(error))) return defaultCinema();
    throw error;
  }
}

export async function saveCinema(db, cinema, app) {
  const key = cinemaConfigKey(app);
  await db.prepare('CREATE TABLE IF NOT EXISTS app_config (key TEXT PRIMARY KEY, value TEXT)').run();
  await db.prepare('INSERT INTO app_config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value')
    .bind(key, JSON.stringify(cinema)).run();
}

export function tmdbConfigured(env) {
  return env.TMDB_COMMERCIAL_ENABLED === 'true' &&
    typeof env.TMDB_READ_TOKEN === 'string' && env.TMDB_READ_TOKEN.trim().length > 0;
}

// Cache par environnement, borné à 64 identités pendant cinq minutes. Les
// requêtes simultanées d'une même référence partagent la même promesse ; un
// échec est retiré du cache pour permettre Réessayer. Ni jeton ni URL privée
// ne sont placés dans une clé ou renvoyés à l'application.
const lookupCaches = new WeakMap();
const TTL = 5 * 60 * 1000;
const MAX_LOOKUPS = 64;
function cacheFor(env) {
  let cache = lookupCaches.get(env);
  if (!cache) {
    cache = { entries: new Map(), configuration: null };
    lookupCaches.set(env, cache);
  }
  return cache;
}

async function officialImages(env, cache) {
  if (cache.configuration?.expires > Date.now()) return cache.configuration.promise;
  const entry = { expires: Date.now() + TTL, promise: null };
  entry.promise = (async () => {
    const response = await fetch('https://api.themoviedb.org/3/configuration', tmdbOptions(env));
    if (!response.ok) throw new Error('tmdb_configuration_unavailable');
    const { images } = await response.json();
    if (images?.secure_base_url !== 'https://image.tmdb.org/t/p/' ||
        !Array.isArray(images.backdrop_sizes)) throw new Error('tmdb_configuration_invalid');
    const phone = ['w780', 'w300', 'w1280'].find(size => images.backdrop_sizes.includes(size));
    const tv = ['w1280', 'w780', 'w300'].find(size => images.backdrop_sizes.includes(size));
    if (!phone || !tv) throw new Error('tmdb_backdrop_size_unavailable');
    return { base: images.secure_base_url, phone, tv };
  })().catch(error => {
    if (cache.configuration === entry) cache.configuration = null;
    throw error;
  });
  cache.configuration = entry;
  return entry.promise;
}

function tmdbOptions(env) {
  return {
    headers: { Authorization: `Bearer ${env.TMDB_READ_TOKEN}`, Accept: 'application/json' },
    redirect: 'error', signal: AbortSignal.timeout(5000),
  };
}

export async function lookupCinema(env, tmdbId, kind) {
  // Même un résultat en cache est inaccessible lorsque la licence est coupée.
  if (!tmdbConfigured(env)) return { status: 503 };
  if (!validIdentity(tmdbId, kind)) return { status: 400 };
  const cache = cacheFor(env);
  const key = `${kind}:${tmdbId}`;
  const existing = cache.entries.get(key);
  if (existing?.expires > Date.now()) return existing.promise;
  const entry = { expires: Date.now() + TTL, promise: null };
  entry.promise = lookupUncached(env, String(tmdbId), kind, cache).then(result => {
    if (result.status !== 200 && cache.entries.get(key) === entry) cache.entries.delete(key);
    return result;
  });
  cache.entries.delete(key);
  cache.entries.set(key, entry);
  while (cache.entries.size > MAX_LOOKUPS) cache.entries.delete(cache.entries.keys().next().value);
  return entry.promise;
}

async function lookupUncached(env, tmdbId, kind, cache) {
  try {
    const [response, images] = await Promise.all([
      fetch(`https://api.themoviedb.org/3/${kind}/${tmdbId}?language=fr-FR`, tmdbOptions(env)),
      officialImages(env, cache),
    ]);
    if (!response.ok) return { status: response.status === 404 ? 404 : 502 };
    const movie = await response.json();
    // Un ID de film et un ID de série sont deux espaces distincts. Une
    // réponse d'un autre titre/type ne peut pas décorer le titre sélectionné.
    if (movie?.id !== Number(tmdbId) ||
        (movie.media_type !== undefined && movie.media_type !== kind)) return { status: 502 };
    const title = kind === 'movie' ? movie.title : movie.name;
    if (typeof title !== 'string') return { status: 502 };
    if (!backdropPath(movie.backdrop_path)) return { status: 404 };
    const details = [
      String(kind === 'movie' ? movie.release_date ?? '' : movie.first_air_date ?? '').slice(0, 4),
      ...(Array.isArray(movie.genres) ? movie.genres.slice(0, 3).map(g => g.name) : []),
      Number.isInteger(movie.runtime) && movie.runtime > 0 ? `${movie.runtime} min` : '',
      'TMDB',
    ].filter(Boolean).join(' · ');
    const tmdb = {
      id: Number(tmdbId), kind, backdropPath: movie.backdrop_path,
      phoneImage: `${images.base}${images.phone}${movie.backdrop_path}`,
      tvImage: `${images.base}${images.tv}${movie.backdrop_path}`,
    };
    const parsed = parseCinema({ enabled: true, seconds: 8, slides: [{
      image: tmdb.tvImage, title, details, tmdb,
      rating: movie.vote_count > 0 && typeof movie.vote_average === 'number' ? Math.round(movie.vote_average * 10) / 10 : null,
    }] });
    return parsed ? { status: 200, slide: parsed.slides[0] } : { status: 502 };
  } catch { return { status: 502 }; }
}

// Projection publique utilisée par toutes les apps : aucune seconde API
// Emotion, aucun second moteur TMDB. Une config désactivée reste un brouillon.
export async function publicCinema(env, { app, device = 'tv', id, kind } = {}) {
  try { cinemaConfigKey(app); } catch { return { status: 400 }; }
  if (!['phone', 'tv'].includes(device) ||
      ((id != null || kind != null) && !validIdentity(id, kind))) return { status: 400 };
  const config = await readCinema(env.DB, app);
  const scope = app == null ? {} : { applicationPackage: app };
  if (!config.enabled) return { status: 200, config: { ...config, ...scope, slides: [] } };
  // La révocation de l'autorisation vaut aussi pour les imports persistés,
  // pas seulement pour une nouvelle lookup. Les visuels manuels historiques
  // restent disponibles ; aucune donnée enregistrée n'est effacée.
  const tmdbEnabled = tmdbConfigured(env);
  let slides = config.slides.filter(slide => tmdbEnabled ||
    (!slide.tmdb && new URL(slide.image).hostname !== 'image.tmdb.org'));
  if (id != null) {
    const result = await lookupCinema(env, id, kind);
    if (!result.slide) return { status: result.status };
    slides = [result.slide];
  }
  return { status: 200, config: {
    ...config, ...scope,
    slides: slides.map(slide => ({ ...slide,
      image: slide.tmdb ? (device === 'phone' ? slide.tmdb.phoneImage : slide.tmdb.tvImage) : slide.image,
    })),
  } };
}
