import { createReadStream, createWriteStream } from 'node:fs';
import { mkdtemp, mkdir, open, readFile, writeFile, rm } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { Readable } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { execFileSync } from 'node:child_process';
import assert from 'node:assert/strict';

// La livraison reprend les octets du build, sans recompiler ni changer la signature.
const sourceName = 'Emotion-TV-internal-candidate.apk';
const deliveryName = 'Emotion-TV-Consolidee-14.apk';
const apkSha = 'b3e214efd2733b9ee1328cb3576c2e8198d2fd6848bcbe1a8382b0a559d69599';
const zipSha = '54228799412f1b405e3a24d530222282535ca658860e8d06a2889dfedff9eaac';
const sourceSha = 'febec32ecc20beed9a5aeb7636ef496b377aa333';
const expectedBytes = 198233185;
async function digest(path) {
  const hash = createHash('sha256');
  for await (const chunk of createReadStream(path)) hash.update(chunk);
  return hash.digest('hex');
}
async function extract(archive, name, destination) {
  const handle = await open(destination, 'wx');
  try { execFileSync('unzip', ['-p', archive, name], { stdio: ['ignore', handle.fd, 'pipe'] }); }
  finally { await handle.close(); }
}
let temporaryDir;
let stage = 'initialisation';
try {
  temporaryDir = await mkdtemp(join(tmpdir(), 'emotion14-'));
  const archive = join(temporaryDir, 'build.zip');
  stage = 'lecture de la source temporaire';
  const source = process.env.EMOTION_CONSOLIDATION_14_BUILD_SOURCE;
  assert.ok(source && new URL(source).protocol === 'https:');
  const response = await fetch(source, { signal: AbortSignal.timeout(240000) });
  assert.equal(response.status, 200);
  await pipeline(Readable.fromWeb(response.body), createWriteStream(archive, { flags: 'wx' }));
  stage = 'verification de l archive';
  assert.equal(await digest(archive), zipSha);
  const names = execFileSync('unzip', ['-Z1', archive], { encoding: 'utf8' }).trim().split('\n');
  for (const name of [sourceName, 'build.json']) assert.equal(names.filter(n => n === name).length, 1);
  await mkdir('out', { recursive: true });
  const apk = join('out', deliveryName);
  stage = 'verification de l APK';
  await extract(archive, sourceName, apk);
  assert.equal(await digest(apk), apkSha);
  execFileSync('unzip', ['-tq', apk], { stdio: 'ignore' });
  const metadataPath = join(temporaryDir, 'build.json');
  await extract(archive, 'build.json', metadataPath);
  const build = JSON.parse(await readFile(metadataPath, 'utf8'));
  assert.equal(build.file, sourceName);
  assert.equal(build.sha256, apkSha);
  assert.equal(build.bytes, expectedBytes);
  assert.equal(build.sourceCommit, sourceSha);
  assert.equal(String(build.runId), '48975126655');
  assert.equal(build.package, 'com.manzilionellm.tvking.emotionreview3');
  assert.equal(build.versionName, '0.4.0-consolidation.1');
  assert.equal(build.versionCode, 14);
  assert.equal(build.official, false);
  assert.equal(build.playSubmissionPerformed, false);
  stage = 'ecriture des fichiers publics';
  await writeFile('out/release.json', JSON.stringify({
    ...build, file: deliveryName, sourceArtifactFile: sourceName,
    distribution: 'public-test-download', official: false
  }, null, 2) + '\n');
  await writeFile('out/sha256.txt', apkSha + '  ' + deliveryName + '\n');
  await writeFile('out/robots.txt', 'User-agent: *\nDisallow: /\n');
  await writeFile('out/index.html', '<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow"><title>Emotion TV — APK consolidé 14</title><style>body{margin:0;padding:32px;background:#111;color:#fff;font:18px/1.6 system-ui}main{max-width:680px;margin:auto}a{color:#92c7ff}a.download{display:inline-block;padding:16px 24px;background:#1664dd;color:#fff;border-radius:12px;font-weight:700}</style><main><h1>Emotion TV</h1><p>Version de test consolidée 14 · Android mobile et Android TV · 198 Mo</p><p><a class="download" href="/' + deliveryName + '" download>Télécharger l’APK</a></p><p>0.4.0-consolidation.1. Version de test, non publiée sur Google Play. Validation sur appareils réels à terminer. Cast désactivé ; Atlas non connecté.</p><p>Si Android refuse une mise à jour pour conflit de signature, conservez vos listes avant toute désinstallation.</p><p><a href="/release.json">Métadonnées du build</a> · <a href="/sha256.txt">Empreinte SHA-256</a></p></main></html>\n');
  console.log('APK Emotion TV code14 verifie : ' + apkSha);
} catch {
  console.error('Livraison Emotion TV arretee : ' + stage);
  process.exitCode = 1;
} finally {
  if (temporaryDir) await rm(temporaryDir, { recursive: true, force: true });
}
