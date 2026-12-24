// Adaptateur local des tests de contrat pour les objets de la version exportée.
// Un magasin par nom, sans remplacer le contrôle réel du quota ni de la clé.
import { pathToFileURL } from 'node:url';
const entry = await import(pathToFileURL(process.env.ATLAS_EXPORT_DIR + '/emotiontv-main.js').href);
function namespace(Type) {
  const members = new Map();
  return {
    getByName(name) {
      if (!members.has(name)) {
        const kv = new Map();
        const instance = new Type({
          storage: {
            transactionSync: (fn) => fn(),
            kv: {
              get: (k) => structuredClone(kv.get(k)),
              put: (k, v) => kv.set(k, structuredClone(v)),
            },
          },
        });
        members.set(name, { fetch: (url, opts) => instance.fetch(new Request(url, opts)) });
      }
      return members.get(name);
    },
  };
}
export default {
  ...entry.default,
  fetch(request, env, ctx) {
    env.IP_RATE_LIMITER ??= namespace(entry.IpRateLimiter);
    env.NOVA_INSTALLATIONS ??= namespace(entry.NovaInstallation);
    return entry.default.fetch(request, env, ctx);
  },
};
export const RealtimeHub = entry.RealtimeHub;
