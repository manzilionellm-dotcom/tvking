import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/core/update/build_flags.dart';
import 'package:tv_king/core/update/zuno_atlas_update.dart';
import 'package:tv_king/core/update/update_check.dart';

const installed = 1794999784;
String location(int code) =>
    'https://github.com/manzilionellm-dotcom/tvking/releases/download/'
    'zuno-download-126-$code/ZUNO-auto-126.apk';
final url = location(installed + 1);

Map<String, dynamic> release({bool mandatory = false}) => {
      'enabled': true,
      'packageName': zunoAtlasPackage,
      'versionName': '126',
      'versionCode': installed + 1,
      'size': 123456789,
      'sha256': 'a' * 64,
      'url': url,
      'mandatory': mandatory,
      'notes': 'Correctifs de lecture',
    };

ZunoUpdate offer(Map<String, dynamic> body) =>
    ZunoUpdate.parse(body, packageName: zunoAtlasPackage, installed: installed);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final oldTv = AppPlatform.isTv;
  final oldZuno = AppPlatform.isZuno;
  setUp(() {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    AppPlatform.configureZuno(isAndroidHandset: true);
  });
  tearDown(() {
    debugDefaultTargetPlatformOverride = null;
    AppPlatform.isTv = oldTv;
    AppPlatform.isZuno = oldZuno;
  });
  setUp(() => SharedPreferences.setMockInitialValues({}));

  test('aucun appel Play ou paquet différent, même si le drapeau est actif',
      () async {
    if (kIsPlayBuild) expect(kZunoAtlasUpdates, isFalse);
    var calls = 0;
    final client = MockClient((req) async {
      calls++;
      return http.Response('{}', 200);
    });
    for (final id in [
      'com.example.wrong',
      if (!kZunoAtlasUpdates) zunoAtlasPackage
    ]) {
      final result =
          await ZunoUpdate.read(client, packageName: id, installed: installed);
      expect(result.status, UpdateCheckStatus.unsupported);
    }
    expect(calls, 0);
  });

  test('une version plus récente exclusivement, facultative ou obligatoire',
      () {
    for (final required in [true, false]) {
      final update = offer(release(mandatory: required));
      expect(update.manifest?.mandatory, required);
      expect(update.status, UpdateCheckStatus.available);
      expect(update.notes, 'Correctifs de lecture');
    }
    for (final build in [installed + 1, installed + 2]) {
      final value = ZunoUpdate.parse(release(mandatory: true),
          packageName: zunoAtlasPackage, installed: build);
      expect(value.status, UpdateCheckStatus.upToDate);
      expect(value.manifest, isNull);
    }
  });

  test('offre invalide ou révoquée, aucun téléchargement ni verrou', () {
    final original = offer(release(mandatory: true)).manifest!;
    for (final change in [
      {'enabled': false},
      {'enabled': 'true'},
      {'packageName': 'com.example.wrong'},
      {'size': 0},
      {'size': 1.5},
      {'sha256': '0000'},
      {'mandatory': 'true'},
      {'versionCode': '1794999785'},
      {'versionName': '127'},
      {'versionCode': installed - 1, 'url': location(installed - 1)},
      {'size': 512 * 1024 * 1024 + 1},
      {'sha256': 'Z' * 64},
      {'url': '$url?x=1'},
      {'url': url.replaceFirst('tvking', 'autre')},
      {'url': url.replaceFirst('https:', 'http:')},
      {'url': url.replaceFirst('github.com', 'github.com.invalid')},
    ]) {
      final value = offer({...release(mandatory: true), ...change});
      expect(value.manifest, isNull);
      expect(value.stillOffers(original), isFalse);
    }
    expect(offer({...release(), 'size': 1}).stillOffers(original), isFalse);
    expect(offer({...release(), 'sha256': 'b' * 64}).stillOffers(original),
        isFalse);
  });
  if (kIsPlayBuild) return;

  test('GET public sans identifiant et sans redirection du manifeste',
      () async {
    final calls = <http.Request>[];
    final result = await ZunoUpdate.read(MockClient((req) async {
      calls.add(req);
      return http.Response.bytes(utf8.encode(jsonEncode(release())), 200);
    }), packageName: zunoAtlasPackage, installed: installed);
    expect(result.status, UpdateCheckStatus.available);
    final req = calls.single;
    expect(req.method, 'GET');
    expect(req.url.path, '/api/zuno125/atlas-update');
    expect(req.url.query, isEmpty);
    expect(req.body, isEmpty);
    expect(req.followRedirects, isFalse);
    expect(req.headers.containsKey('Authorization'), isFalse);
    expect(req.headers.containsKey('X-Device-Key'), isFalse);
    for (final response in [
      http.Response('{}', 503),
      http.Response('[]', 200),
      http.Response('x' * 20000, 200)
    ]) {
      final failed = await ZunoUpdate.read(MockClient((req) async => response),
          packageName: zunoAtlasPackage, installed: installed);
      expect(failed.status, UpdateCheckStatus.unavailable);
    }
  });

  test('report facultatif 24 h par version, horloge reculée et contrôle manuel',
      () async {
    final first = offer(release()).manifest!;
    final next = offer({
      ...release(),
      'versionCode': installed + 2,
      'url': location(installed + 2)
    }).manifest!;
    final mandatory = offer(release(mandatory: true)).manifest!;
    final now = DateTime.utc(2026, 1, 1);
    await ZunoLater.save(first, now: now);
    expect(
        await ZunoLater.hidden(first,
            manual: false,
            now: now.add(const Duration(hours: 23, minutes: 59))),
        isTrue);
    expect(await ZunoLater.hidden(first, manual: true, now: now), isFalse);
    expect(await ZunoLater.hidden(next, manual: false, now: now), isFalse);
    expect(await ZunoLater.hidden(mandatory, manual: false, now: now), isFalse);
    expect(
        await ZunoLater.hidden(first,
            manual: false, now: now.add(const Duration(hours: 24))),
        isFalse);
    await ZunoLater.save(first, now: now);
    expect(
        await ZunoLater.hidden(first,
            manual: false, now: now.subtract(const Duration(minutes: 1))),
        isFalse);
  });

  test('espace nécessaire, sans compter deux fois une APK validée', () {
    ZunoSpace? check(int free, bool cached) =>
        ZunoSpace.warning(sizeBytes: 100, freeBytes: free, cached: cached);
    expect(check(-1, false), isNull);
    expect(check(299, false)?.requiredBytes, 300);
    expect(check(300, false), isNull);
    expect(check(199, true)?.requiredBytes, 200);
    expect(check(200, true), isNull);
  });

  test('interruption réseau, un seul nouvel essai après confirmation Atlas',
      () async {
    for (final (network, valid, attempts) in [
      (true, true, 2),
      (true, false, 1),
      (false, true, 1)
    ]) {
      var calls = 0;
      var confirmations = 0;
      final data = await zunoTransfer<String>(
          download: (interrupted) async {
            calls++;
            if (network) interrupted();
            return null;
          },
          confirm: () async {
            confirmations++;
            return valid;
          },
          delay: Duration.zero);
      expect(data, isNull);
      expect(calls, attempts);
      expect(confirmations, network ? 1 : 0);
    }
  });

  test('redirections limitées aux fichiers de release GitHub HTTPS', () async {
    for (final (target, ok) in [
      ('https://release-assets.githubusercontent.com/a?token=demo', true),
      ('https://objects.githubusercontent.com/a', true),
      ('http://release-assets.githubusercontent.com/a', false),
      ('https://release-assets.githubusercontent.com.invalid/a', false),
      ('https://autre@release-assets.githubusercontent.com/a', false),
      ('https://example.invalid/a', false),
      ('file:///a', false),
    ]) {
      var calls = 0;
      final client = MockClient((req) async {
        calls++;
        if (calls == 1) {
          return http.Response('', 302, headers: {'location': target});
        }
        return http.Response('fichier', 200);
      });
      final work = ZunoUpdate.fetchApk(client, offer(release()).manifest!);
      if (ok) {
        expect((await work).statusCode, 200);
      } else {
        await expectLater(work, throwsFormatException);
      }
      expect(calls, ok ? 2 : 1);
    }
  });
}
