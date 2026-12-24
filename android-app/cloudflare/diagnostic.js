// Lecture technique privée. Ni le code ni les données de source ne doivent
// sortir dans une URL, une trace ou une réponse. Une recherche ne consomme
// jamais de jumelage et ne déclenche aucune action vers l'appareil.
import { epochMs, epochSql } from './page_query.js';
import { encryptionKeyMaterial } from './secret_box.js';

const WEEK = 7 * 86400000;
const EMPTY = 'DONNÉES INSUFFISANTES';
const text = new TextEncoder();
const safe = (v) => (typeof v === 'string' && /^[\p{L}\p{N} ()+_.-]{1,60}$/u.test(v) ? v : null);
const date = (v) => (v == null ? null : epochMs(v));

function finding(topic, now, n, evidence, cause, action, verify, confidence = 'faible') {
  return {
    topic,
    start: now - WEEK,
    end: now,
    n,
    evidence,
    cause: cause || EMPTY,
    confidence: cause ? confidence : 'indéterminée',
    action,
    verify,
  };
}

// Reprendre les domaines d'indexation des applications existantes. Aucune
// recherche par préfixe, aucun déchiffrement de code, aucune clé de repli.
async function index(key, message, hex = false) {
  const hmac = await crypto.subtle.importKey(
    'raw',
    text.encode(key),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const bytes = new Uint8Array(await crypto.subtle.sign('HMAC', hmac, text.encode(message)));
  return hex
    ? Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
    : btoa(String.fromCharCode(...bytes));
}

async function paired(env, tables, code, now) {
  const keys = [
    encryptionKeyMaterial(env),
    encryptionKeyMaterial({ SOURCE_ENCRYPTION_KEY: env.EMOTIONTV_SOURCE_KEY }),
  ];
  const matched = [];
  for (const [family, prefix, key] of [
    ['novatube4k', 'nova-pair-v1:', keys[0]],
    ['emotiontv', 'emotiontv-pair-v1:', keys[1]],
    ['zuno125', 'zuno125-pair:', keys[0]],
  ]) {
    const zuno = family === 'zuno125';
    const table = family + (zuno ? '_codes' : '_pairings');
    if (!tables.has(table)) continue;
    if (!key) throw Error('unavailable');
    const tag = (zuno && code.length === 7 ? '7:' : '') + (await index(key, prefix + code));
    const row = await env.DB.prepare(
      `SELECT d.mac FROM ${table} p JOIN ${family}_devices d
      ON p.device_id=d.device_id AND p.key_hash=d.${zuno ? 'key_hash' : 'device_key_hash'}
      ${zuno ? '' : 'AND p.mac=d.mac'} WHERE p.tag=? AND p.used_at IS NULL AND p.expires_at>?`,
    )
      .bind(tag, now)
      .first();
    if (row) matched.push(row.mac);
  }
  return matched;
}

function address(q) {
  const s = q.replace(/[.: -]/g, '').toUpperCase();
  if (/^((MK|EM)[0-9A-F]{10}|[0-9A-F]{12})$/.test(s)) return s.match(/../g).join(':');
  return null;
}

// Les jumelages enregistrent leurs propres étapes d'import. Un contact TV
// ou un accusé de configuration ne prouve pas l'import par le lecteur.
function operations(tables) {
  return [
    ['zuno125', 'zuno125_operations', 'id', 'updated_at'],
    ['novatube4k', 'novatube4k_pair_operations', 'operation_id', 'created_at'],
    ['emotiontv', 'emotiontv_pair_operations', 'operation_id', 'created_at'],
  ].filter(([app, table]) => tables.has(table) && tables.has(app + '_devices'));
}

async function findDevices(env, tables, q, now) {
  const numeric = /^\d{6,7}$/.test(q);
  const mac = address(q);
  const db = env.DB;
  let where, args;
  if (numeric) {
    const matches = await paired(env, tables, q, now);
    if (matches.length !== 1) return { error: matches.length ? 409 : 404 };
    where = 'd.mac=?';
    args = matches;
  } else if (mac) {
    // Une adresse matérielle peut correspondre à plusieurs installations.
    const extra = ['novatube4k', 'emotiontv']
      .filter((f) => tables.has(f + '_devices') && !/^(MK|EM):/.test(mac))
      .map((f) => 'd.mac IN (SELECT mac FROM ' + f + '_devices WHERE raw_mac=?)');
    where = ['d.mac=?', ...extra].join(' OR ');
    args = [mac, ...extra.map(() => mac)];
  } else {
    const terms = ['d.id=?', 'd.customer_id=?'];
    args = [q, q];
    if (tables.has('box_orders')) {
      terms.push('d.mac IN (SELECT mac FROM box_orders WHERE order_id=? OR trace_id=?)');
      args.push(q, q);
    }
    for (const [app, table, id] of operations(tables)) {
      terms.push(
        `d.mac IN (SELECT b.mac FROM ${table} o JOIN ${app}_devices b ON o.device_id=b.device_id WHERE o.${id}=?)`,
      );
      args.push(q);
    }
    where = terms.join(' OR ');
  }
  // D'anciennes installations n'ont pas encore reçu les colonnes d'inventaire.
  const columns = new Set(
    (await db.prepare("SELECT name FROM pragma_table_info('devices')").all()).results.map((r) => r.name),
  );
  const fields = ['device_model', 'android_release', 'app_version', 'block_status']
    .map((name) => (columns.has(name) ? 'd.' + name : 'NULL AS ' + name))
    .join(',');
  const { results } = await db
    .prepare(
      `SELECT d.id,d.mac,d.last_seen_at,${fields}
    FROM devices d WHERE ${where} ORDER BY d.id LIMIT 6`,
    )
    .bind(...args)
    .all();
  if (mac && results.length > 1) return { error: 409 };
  return { rows: results };
}

async function playback(env, id, now) {
  const key = encryptionKeyMaterial({ SOURCE_ENCRYPTION_KEY: env.EMOTIONTV_SOURCE_KEY });
  if (!key) return null;
  const member = await index(key, 'emotiontv-pilot-v1:device:' + id, true);
  const row = await env.DB.prepare(
    `SELECT COUNT(*) reports, MAX(received) latest,
    SUM(starts) starts, SUM(first_frames) frames, SUM(startup_ms) startup, SUM(zaps) zaps,
    SUM(zap_frames) zap_frames, SUM(zap_ms) zap, SUM(stalls) stalls, SUM(failures) failures,
    SUM(network) network,SUM(retries) retries,SUM(recovered) recovered
    FROM emotiontv_pilot_reports WHERE member=? AND received BETWEEN ? AND ?`,
  )
    .bind(member, now - WEEK, now)
    .first();
  if (!row.reports) return null;
  const { startup, zap, ...metrics } = row;
  return {
    ...metrics,
    first_frame_ms: row.frames ? Math.round(startup / row.frames) : null,
    zap_ms: row.zap_frames ? Math.round(zap / row.zap_frames) : null,
  };
}

function order(row, now) {
  const created = date(row.created_at);
  const applied = date(row.applied_srv),
    failed = date(row.failed_srv),
    received = date(row.received_srv);
  // L'ancien serveur renseignait les deux horloges au même instant.
  // Une date de réception distincte ne peut pas en être déduite.
  const receipt = received && received !== applied && received !== failed ? received : null;
  let state = row.state;
  if (
    (state === 'applied' && !applied) ||
    (state === 'failed' && !failed) ||
    (state === 'received' && !receipt)
  )
    state = 'unconfirmed';
  if (created && now - created > 600000 && ['sent', 'received', 'created'].includes(state)) state = 'expired';
  return {
    id: safe(row.order_id),
    kind: safe(row.kind),
    state: safe(state),
    created,
    received: receipt,
    applied,
    failed,
    revision: row.config_rev,
  };
}

// Même ordre de priorité que les compteurs. Une date seule ne lève
// jamais une suspension, un essai sans échéance reste indéterminé.
function licenseState(l, now) {
  if (l.status !== 'active') return safe(l.status);
  if (l.expires_at === null) return /^trial/i.test(l.plan) ? 'inactive' : 'active';
  if (!Number.isInteger(l.expires_at)) return 'unknown';
  return (date(l.expires_at) ?? 0) > now ? 'active' : 'expired';
}

async function device(env, tables, d, q, now) {
  const db = env.DB;
  const ref = /^\d{6,7}$/.test(q) ? null : q;
  const queries = {
    licenses: db
      .prepare(
        'SELECT app_id,plan,status,expires_at FROM licenses WHERE device_id=? ORDER BY app_id LIMIT 20',
      )
      .bind(d.id),
  };
  if (tables.has('box_orders'))
    queries.orders = db
      .prepare(
        `SELECT order_id,kind,state,created_at,received_srv,applied_srv,failed_srv,config_rev
      FROM box_orders WHERE mac=? ORDER BY CASE WHEN order_id=? OR trace_id=? THEN 0 ELSE 1 END,created_at DESC LIMIT 20`,
      )
      .bind(d.mac, ref, ref);
  for (const [app, table, id, stamp] of operations(tables)) {
    queries[table] = db
      .prepare(
        `SELECT o.${id} AS id,o.source_rev AS revision,o.state,o.${stamp} AS stamp
      FROM ${table} o JOIN ${app}_devices b ON o.device_id=b.device_id
      WHERE b.mac=? ORDER BY CASE WHEN o.${id}=? THEN 0 ELSE 1 END,o.${stamp} DESC LIMIT 10`,
      )
      .bind(d.mac, ref);
  }
  if (tables.has('device_sources'))
    queries.sources = db
      .prepare('SELECT type,updated_at FROM device_sources WHERE mac=? LIMIT 20')
      .bind(d.mac);
  if (tables.has('source_revisions'))
    queries.revisions = db
      .prepare(
        `SELECT rev,state,item_count,acked_at,rollback_of
    FROM source_revisions WHERE mac=? ORDER BY rev DESC LIMIT 5`,
      )
      .bind(d.mac);
  if (tables.has('panel_alert_events'))
    queries.incidents = db
      .prepare(
        `SELECT source_kind,COUNT(*) n,MAX(created_at) latest
    FROM panel_alert_events WHERE type='problem' AND mac=? AND created_at BETWEEN ? AND ? GROUP BY source_kind LIMIT 10`,
      )
      .bind(d.mac, now - WEEK, now);
  if (tables.has('presence'))
    queries.signal = db.prepare('SELECT last_seen FROM presence WHERE mac=?').bind(d.mac);
  if (tables.has('emotiontv_devices'))
    queries.emotion = db
      .prepare(
        'SELECT device_id,dvr_enabled FROM emotiontv_devices WHERE mac=? AND device_id=? AND device_key_hash IS NOT NULL',
      )
      .bind(d.mac, d.id);
  if (tables.has('novatube4k_devices'))
    queries.nova = db
      .prepare(
        'SELECT device_id FROM novatube4k_devices WHERE mac=? AND device_id=? AND device_key_hash IS NOT NULL',
      )
      .bind(d.mac, d.id);
  if (tables.has('zuno125_devices'))
    queries.zuno = db
      .prepare('SELECT device_id FROM zuno125_devices WHERE mac=? AND key_hash IS NOT NULL')
      .bind(d.mac);
  const batch = await db.batch(Object.values(queries));
  const rows = Object.fromEntries(Object.keys(queries).map((k, i) => [k, batch[i].results]));
  const names = [
    ['emotion', 'Emotion TV'],
    ['nova', 'NovaTube'],
    ['zuno', 'ZUNO'],
  ].filter(([k]) => rows[k]?.length);
  const conflict = names.length > 1;
  const app = names.length === 1 ? names[0][1] : null;
  const emotion = app === 'Emotion TV' ? rows.emotion[0] : null;
  const metrics =
    emotion && tables.has('emotiontv_pilot_reports') ? await playback(env, emotion.device_id, now) : null;
  const orders = (rows.orders ?? []).map((o) => order(o, now));
  const imports = operations(tables).flatMap(([family, table, , stamp]) =>
    rows[table].map((o) => ({
      family,
      id: safe(o.id),
      revision: o.revision,
      state: safe(o.state),
      confirmed: o.state === 'import_completed',
      stamp: date(o.stamp),
      updated: stamp === 'updated_at',
    })),
  );
  const sync = orders
    .filter((o) => ['source', 'source_clear'].includes(o.kind) && o.created >= now - WEEK && o.created <= now)
    .sort((a, b) => b.created - a.created);
  const last = sync[0];
  const seen = Math.max(date(d.last_seen_at) || 0, date(rows.signal?.[0]?.last_seen) || 0) || null;
  const recent = !!seen && seen <= now && now - seen < 90000;
  const observed = metrics?.starts > 0;
  const findings = [
    finding(
      'Lecture',
      now,
      metrics?.reports || 0,
      metrics
        ? `${metrics.starts} démarrages, ${metrics.stalls} interruptions, ${metrics.failures} erreurs, ${metrics.network} réseau`
        : 'Aucun rapport de lecture attribuable',
      observed && metrics.stalls >= 2 && metrics.network > 0
        ? 'Instabilité réseau possible, corrélation à vérifier'
        : null,
      'Comparer le même contenu sur une autre connexion',
      'Comparer interruptions et erreurs sur une durée identique',
    ),
    finding(
      'Listes',
      now,
      sync.length,
      last ? `Dernière commande de liste • ${last.state}` : 'Aucune commande de liste observée',
      last?.state === 'failed'
        ? 'Échec déclaré par le lecteur'
        : last?.state === 'expired'
          ? 'Accusé final absent dans le délai'
          : null,
      'Contrôler la connexion et la révision avant toute reprise',
      'Vérifier un accusé appliqué pour la même révision',
      'élevée',
    ),
    finding(
      'Corrections',
      now,
      metrics?.retries || 0,
      metrics ? `${metrics.recovered} reprises signalées` : 'Aucune comparaison avant et après',
      null,
      'Associer le résultat à une opération',
      'Comparer des sessions avant et après la correction',
    ),
  ];
  if (seen && seen < now - 86400000)
    findings.push(
      finding(
        'Activité',
        now,
        seen >= now - WEEK ? 1 : 0,
        'Dernier contact il y a plus de 24 h',
        'Appareil silencieux, connexion actuelle inconnue',
        'Vérifier la veille et le réseau',
        'Contrôler le prochain contact horodaté',
      ),
    );
  if (conflict)
    findings.push(
      finding(
        'Identité',
        now,
        names.length,
        'Plusieurs associations pour la même adresse',
        'Conflit possible',
        'Vérifier les installations, ne rien transférer',
        'Confirmer avec le propriétaire de la box',
      ),
    );
  return {
    mac: d.mac,
    app,
    version: safe(d.app_version),
    model: safe(d.device_model),
    android: safe(d.android_release),
    last_seen: seen,
    recent,
    blocked: safe(d.block_status),
    dvr: emotion ? emotion.dvr_enabled === 1 : null,
    licenses: rows.licenses.map((l) => ({
      app: safe(l.app_id),
      plan: safe(l.plan),
      stored: safe(l.status),
      effective: licenseState(l, now),
      expires: date(l.expires_at),
    })),
    sources: rows.sources?.map((s) => ({ type: safe(s.type), updated: date(s.updated_at) })) ?? null,
    revisions: rows.revisions ?? null,
    incidents: rows.incidents ?? null,
    orders,
    imports,
    playback: metrics,
    findings,
  };
}

async function fleet(db, tables, now) {
  const start = now - WEEK;
  const ranked = tables.has('atlas_quality_samples')
    ? (
        await db
          .prepare(
            `SELECT scope,label,SUM(measured) n,SUM(bad) bad
    FROM atlas_quality_samples WHERE bucket BETWEEN ? AND ? AND scope IN ('version','country')
      AND label NOT LIKE 'Non identifi%' AND label NOT LIKE '%inconnue%' AND label<>'Inconnu'
    GROUP BY scope,label HAVING SUM(measured)>=20 ORDER BY SUM(bad)*1.0/SUM(measured) DESC,SUM(measured) DESC LIMIT 200`,
          )
          .bind(start, now)
          .all()
      ).results
    : [];
  const findings = ['country', 'version'].map((scope, i) => {
    const row = ranked.find(
      (x) => x.scope === scope && (i ? /^[\p{L}\d .·_+/-]{1,80}$/u : /^[A-Z]{2}$/).test(x.label),
    );
    return finding(
      i ? 'Version' : 'Pays',
      now,
      row?.n || 0,
      row
        ? `${row.label} • ${row.bad}/${row.n} observations de qualité sous 70`
        : 'Aucun groupe identifié avec 20 mesures',
      row && row.bad / row.n >= 0.4 ? 'Fréquence élevée de lectures dégradées, origine inconnue' : null,
      'Comparer par version et par réseau',
      'Recalculer le taux sur la période suivante',
    );
  });
  const exp = epochSql('expires_at');
  const renewal = await db
    .prepare(
      `SELECT COUNT(*) n,COUNT(DISTINCT device_id) devices FROM licenses WHERE status='active'
    AND plan NOT LIKE 'trial%' AND ${exp}>? AND ${exp}<=?`,
    )
    .bind(now, now + WEEK)
    .first();
  findings.push(
    finding(
      'Non-renouvellement',
      now,
      renewal.n,
      `${renewal.devices} appareils hors essai à échéance sous 7 jours`,
      null,
      'Vérifier les renouvellements confirmés',
      'Comparer avec les paiements après échéance',
    ),
  );
  let risks = [];
  if (tables.has('presence')) {
    const active = tables.has('atlas_online_reports');
    const seen = epochSql('p.last_seen');
    // La table historique n'a pas toujours de colonne playing. Le dernier
    // rapport du lecteur doit correspondre au même battement de présence.
    risks = (
      await db
        .prepare(
          `SELECT d.mac FROM presence p JOIN devices d ON d.mac=p.mac
      ${active ? 'LEFT JOIN atlas_online_reports r ON r.mac=p.mac AND r.signal_at=' + seen : ''}
      WHERE ${seen} BETWEEN ? AND ? AND trim(COALESCE(p.channel,''))<>''
        AND ${active ? 'r.playing IS NOT 0 AND CASE WHEN r.signal_at IS NOT NULL THEN r.quality ELSE p.quality END' : 'p.quality'} BETWEEN 0 AND 69
      ORDER BY p.quality LIMIT 20`,
        )
        .bind(now - 90000, now)
        .all()
    ).results;
  }
  findings.push({
    ...finding(
      'Lecture en cours',
      now,
      risks.length,
      risks.length ? risks.map((r) => r.mac).join(' · ') : 'Aucun signal dégradé disponible',
      risks.length ? 'Qualité sous 70, au plus 20 appareils affichés' : null,
      'Ouvrir la fiche concernée',
      'Relire le prochain signal',
    ),
    start: now - 90000,
  });
  findings.push(
    finding(
      'Mises à jour',
      now,
      0,
      'Aucune cible de version validée par application',
      null,
      'Vérifier le canal de diffusion',
      'Comparer le numéro de build à la cible autorisée',
    ),
  );
  return { findings, devices: [] };
}

export async function diagnostic(request, env, user, headers) {
  const send = (data, status = 200) => Response.json(data, { status, headers });
  const fail = (status) => send({ error: 'diagnostic_unavailable' }, status);
  if (typeof user?.sid !== 'string' || !user.sid || !user.sub) return fail(401);
  if (!request.headers.get('content-type')?.toLowerCase().startsWith('application/json')) return fail(415);
  if (!request.body || Number(request.headers.get('content-length')) > 512) return fail(400);
  const reader = request.body.getReader(),
    data = new Uint8Array(512);
  let length = 0;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    if (length + value.length > 512) {
      void reader.cancel();
      return fail(400);
    }
    data.set(value, length);
    length += value.length;
  }
  let input;
  try {
    input = JSON.parse(new TextDecoder().decode(data.subarray(0, length)));
  } catch {
    return fail(400);
  }
  if (typeof input?.query !== 'string' || Object.keys(input).length !== 1) return fail(400);
  const q = input.query.trim(),
    now = Date.now();
  if (q && !/^[a-zA-Z0-9_.:-]{1,96}$/.test(q)) return fail(400);
  const code = /^\d{6,7}$/.test(q);
  // Compteur atomique par opérateur, distinct pour les codes à durée courte.
  const quota = await env.DB.prepare(
    `INSERT INTO rate_limits(k,count,window_start) VALUES(?,1,?)
    ON CONFLICT(k) DO UPDATE SET count=CASE WHEN window_start<=?-60000 THEN 1 ELSE count+1 END,
    window_start=CASE WHEN window_start<=?-60000 THEN ? ELSE window_start END
    WHERE count<? OR window_start<=?-60000 RETURNING count`,
  )
    .bind('diag:' + (code ? 'code:' : 'view:') + user.sub, now, now, now, now, code ? 10 : 60, now)
    .first();
  if (!quota) return fail(429);
  const tables = new Set(
    (await env.DB.prepare("SELECT name FROM sqlite_master WHERE type='table'").all()).results.map(
      (r) => r.name,
    ),
  );
  if (!q) return send(await fleet(env.DB, tables, now));
  const result = await findDevices(env, tables, q, now);
  if (result.error || !result.rows?.length) return fail(result.error || 404);
  const devices = await Promise.all(result.rows.slice(0, 5).map((d) => device(env, tables, d, q, now)));
  return send({ devices, truncated: result.rows.length > 5 });
}
