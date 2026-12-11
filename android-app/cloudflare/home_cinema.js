// Configuration publique, séparée des licences et des listes privées.
const KEY = 'home_cinema.v1';
export const defaultCinema = () => ({ enabled: false, seconds: 8, slides: [] });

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
    slides.push({ title, details, image, rating: slide.rating });
  }
  return { enabled: data.enabled, seconds: data.seconds, slides };
}

export async function readCinema(db) {
  if (!db) return defaultCinema();
  try {
    const row = await db.prepare('SELECT value FROM app_config WHERE key = ?').bind(KEY).first();
    return row ? parseCinema(JSON.parse(row.value)) ?? defaultCinema() : defaultCinema();
  } catch (error) {
    if (/no such table: app_config/i.test(String(error))) return defaultCinema();
    throw error;
  }
}

export async function saveCinema(db, cinema) {
  await db.prepare('CREATE TABLE IF NOT EXISTS app_config (key TEXT PRIMARY KEY, value TEXT)').run();
  await db.prepare('INSERT INTO app_config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value')
    .bind(KEY, JSON.stringify(cinema)).run();
}

export function tmdbConfigured(env) {
  return env.TMDB_COMMERCIAL_ENABLED === 'true' &&
    typeof env.TMDB_READ_TOKEN === 'string' && env.TMDB_READ_TOKEN.trim().length > 0;
}

export async function lookupCinema(env, tmdbId, kind) {
  if (!tmdbConfigured(env)) return { status: 503 };
  if (!/^[1-9]\d{0,8}$/.test(tmdbId ?? '') || !['movie', 'tv'].includes(kind)) return { status: 400 };
  try {
    const options = {
      headers: { Authorization: `Bearer ${env.TMDB_READ_TOKEN}`, Accept: 'application/json' },
      redirect: 'error', signal: AbortSignal.timeout(5000),
    };
    const [response, configuration] = await Promise.all([
      fetch(`https://api.themoviedb.org/3/${kind}/${tmdbId}?language=fr-FR`, options),
      fetch('https://api.themoviedb.org/3/configuration', options),
    ]);
    if (!response.ok) return { status: response.status === 404 ? 404 : 502 };
    if (!configuration.ok) return { status: 502 };
    const { images } = await configuration.json();
    if (images?.secure_base_url !== 'https://image.tmdb.org/t/p/' ||
        !Array.isArray(images.backdrop_sizes)) return { status: 502 };
    const size = ['w1280', 'w780', 'w300'].find(s => images.backdrop_sizes.includes(s));
    if (!size) return { status: 502 };
    const movie = await response.json();
    if (!/^\/[A-Za-z0-9._-]+\.(?:jpeg|jpg|webp|png)$/i.test(movie.backdrop_path ?? '')) return { status: 404 };
    const details = [
      String(movie.release_date ?? movie.first_air_date ?? '').slice(0, 4),
      ...(Array.isArray(movie.genres) ? movie.genres.slice(0, 3).map(g => g.name) : []),
      Number.isInteger(movie.runtime) && movie.runtime > 0 ? `${movie.runtime} min` : '',
      'TMDB',
    ].filter(Boolean).join(' · ');
    const parsed = parseCinema({ enabled: true, seconds: 8, slides: [{
      image: `${images.secure_base_url}${size}${movie.backdrop_path}`,
      title: movie.title ?? movie.name ?? '', details,
      rating: movie.vote_count > 0 && typeof movie.vote_average === 'number' ? Math.round(movie.vote_average * 10) / 10 : null,
    }] });
    return parsed ? { status: 200, slide: parsed.slides[0] } : { status: 502 };
  } catch { return { status: 502 }; }
}
