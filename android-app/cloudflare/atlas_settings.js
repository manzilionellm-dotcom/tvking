const KEY = 'atlas_settings.v1';
export const atlasDefaults = () => ({ macVisible: 12, login: { enabled: false, title: '', subtitle: '', look: 'classic' } });

export function parseAtlasSettings(input) {
  const { macVisible, login } = input ?? {};
  if (![4, 6, 8, 12].includes(macVisible) || !login || typeof login.enabled !== 'boolean'
      || !['classic', 'amber'].includes(login.look)) return null;
  const text = (value, max) => typeof value === 'string' && !/[\u0000-\u001f\u007f]/.test(value)
    && value.length <= max ? value.trim() : null;
  const title = text(login.title, 40);
  const subtitle = text(login.subtitle, 100);
  if (title === null || subtitle === null) return null;
  return { macVisible, login: { enabled: login.enabled, title, subtitle, look: login.look } };
}

export async function readAtlasSettings(db) {
  if (!db) return atlasDefaults();
  try {
    const row = await db.prepare('SELECT value FROM app_config WHERE key = ?').bind(KEY).first();
    return row ? parseAtlasSettings(JSON.parse(row.value)) ?? atlasDefaults() : atlasDefaults();
  } catch (e) {
    if (e instanceof SyntaxError || /no such table: app_config/i.test(String(e))) return atlasDefaults();
    throw e;
  }
}

export function publicLogin(settings) {
  return settings.login.enabled ? settings.login : atlasDefaults().login;
}

export async function writeAtlasSettings(db, settings) {
  await db.prepare('CREATE TABLE IF NOT EXISTS app_config (key TEXT PRIMARY KEY, value TEXT)').run();
  await db.prepare('INSERT INTO app_config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value')
    .bind(KEY, JSON.stringify(settings)).run();
}

export function validExpiry(value, now) {
  return Number.isSafeInteger(value) && value > now && value <= now + 3660 * 86400000;
}
