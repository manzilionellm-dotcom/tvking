// Exécuter uniquement sur une copie locale du Worker. Aucune connexion réseau.
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import assert from 'node:assert/strict';
import test from 'node:test';
import { createD1 } from './test_support/d1_sqlite.mjs';
globalThis.fetch = () => assert.fail('Appel externe interdit');
const mod = await import(pathToFileURL(resolve(process.argv[2], 'online_support.js')).href);
const now = Math.floor(Date.now() / 300000) * 300000;
async function setup(t, extended = true) {
  const { db, DB, faults } = createD1({ schema: false });
  t.after(() => db.close());
  db.exec(`CREATE TABLE presence(mac TEXT PRIMARY KEY,ip TEXT,country TEXT,last_seen INTEGER,channel TEXT,quality INTEGER);
    CREATE TABLE devices(id TEXT PRIMARY KEY,mac TEXT UNIQUE,label TEXT,device_model TEXT,app_version TEXT,last_seen_at INTEGER);
    INSERT INTO devices VALUES ('dev','A',NULL,'TV','1',${now});
    INSERT INTO presence VALUES ('A',NULL,'BE',${now},'Test',NULL);`);
  if (extended)
    db.exec(`CREATE TABLE zuno125_devices (device_id TEXT PRIMARY KEY, mac TEXT UNIQUE, key_hash TEXT);
    CREATE TABLE emotiontv_devices (device_id TEXT PRIMARY KEY, mac TEXT UNIQUE, device_key_hash TEXT);
    CREATE TABLE novatube4k_devices (device_id TEXT PRIMARY KEY, mac TEXT UNIQUE, raw_mac TEXT, device_key_hash TEXT);
    INSERT INTO zuno125_devices VALUES ('z125_fixture','A','ok');`);
  async function rows(q = '') {
    const response = await mod.readOnlineSupport(
      new Request('https://fixture.test/api/v1/online?' + q),
      { DB },
      now,
    );
    return response.items;
  }
  async function report(body) {
    await mod.recordSupportSignal({ DB }, 'A', body, now);
  }
  async function sample() {
    await mod.scheduledQuality({ cron: '*/5 * * * *', scheduledTime: now }, { DB }, now);
    return db.prepare("SELECT watching,measured,bad FROM atlas_quality_samples WHERE scope='fleet'").get();
  }
  return { db, rows, report, sample, faults };
}

test('signal sans paquet, clé enregistrée exigée, pas de qualité inventée', async (t) => {
  const { db, rows, report, sample } = await setup(t);
  await report({ playing: true });
  assert.equal((await rows())[0].app_name, 'ZUNO');
  const aggregate = await sample();
  assert.equal(aggregate.watching, 1);
  assert.equal(aggregate.measured, 0);
  db.exec('UPDATE zuno125_devices SET key_hash=NULL');
  assert.equal((await rows())[0].app_name, 'Non identifiée');
});
test('Emotion filtrable, conflit et changement de fiche laissés sans attribution', async (t) => {
  const { db, report, rows } = await setup(t);
  await report({ quality: 43 });
  db.exec("INSERT INTO emotiontv_devices VALUES ('dev','A','ok')");
  assert.equal((await rows())[0].app_name, 'Non identifiée');
  db.exec('DELETE FROM zuno125_devices');
  assert.equal((await rows('app=Emotion%20TV'))[0].app_name, 'Emotion TV');
  assert.equal((await rows('app=ZUNO')).length, 0);
  db.exec("UPDATE devices SET id='other'");
  assert.equal((await rows())[0].app_name, 'Non identifiée');
});
test('un signal de paquet incompatible ne peut décider seul en cas de conflit', async (t) => {
  const { report, rows } = await setup(t);
  await report({ quality: 100, packageName: 'com.sevenmotion.novatube.tv' });
  assert.equal((await rows())[0].app_name, 'Non identifiée');
});
test('installation ancienne, dates distinctes, 0 mesuré et refus de réutiliser une donnée périmée', async (t) => {
  const { db, rows, report, sample } = await setup(t, false);
  await report({ quality: 0, packageName: 'com.sevenmotion.tv.seven_tv' });
  assert.equal((await rows())[0].app_name, 'ZUNO');
  assert.equal((await sample()).bad, 1);
  db.exec('UPDATE presence SET last_seen=last_seen-100');
  assert.equal((await rows())[0].quality, null);
  assert.equal((await rows())[0].app_name, 'Non identifiée');
});
test('panne locale signalée sans MAC ni texte SQL, sans interrompre le lecteur', async (t) => {
  const { report, faults } = await setup(t);
  const notices = [];
  t.mock.method(console, 'warn', (...v) => notices.push(v.join(' ')));
  faults.add({ match: /INSERT INTO atlas_online_reports/, error: new Error('example-private') });
  await report({ quality: 75 });
  assert.equal(notices.length, 1);
  assert.equal(notices[0], '[atlas] support_signal_write_failed');
});
test('le contrôle de licence NovaTube conserve seulement la mesure originale encore fraîche', async (t) => {
  const atlas = await import(pathToFileURL(resolve(process.argv[2], 'atlas-live.js')).href);
  const { db, DB } = createD1({ schema: false });
  t.after(() => db.close());
  await atlas.recordPresence({ DB }, 'A', '', 'BE', now - 35000, 'Test', 42);
  await atlas.recordPresence({ DB }, 'A', '', 'BE', now, '', null, now - 90000);
  const read = () => db.prepare('SELECT channel,last_seen FROM presence').get();
  assert.equal(read().channel, 'Test');
  assert.equal(read().last_seen, now - 35000);
  await atlas.recordPresence({ DB }, 'A', '', 'BE', now + 90000, '', null, now);
  assert.equal(read().channel, '');
});
