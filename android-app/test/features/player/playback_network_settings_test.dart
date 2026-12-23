import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:tv_king/features/player/data/playback_network_settings.dart';
import 'package:tv_king/features/player/presentation/playback_network_screen.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('zuno/playback_network');
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late PlaybackNetworkSettings settings;
  String? stored;
  bool readFails = false;
  bool writeFails = false;
  bool clearFails = false;
  final calls = <MethodCall>[];

  PlaybackNetworkConfig relay({
    bool enabled = true,
    List<String> sourceHosts = const <String>[],
    String host = 'relay.example',
  }) =>
      PlaybackNetworkConfig(
        enabled: enabled,
        host: host,
        port: 3128,
        username: 'viewer',
        password: 'private-value',
        sourceHosts: sourceHosts,
      );

  setUp(() {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    settings = PlaybackNetworkSettings.forTesting();
    stored = null;
    readFails = false;
    writeFails = false;
    clearFails = false;
    calls.clear();
    messenger.setMockMethodCallHandler(channel, (call) async {
      calls.add(call);
      switch (call.method) {
        case 'readSettings':
          if (readFails) throw PlatformException(code: 'network_read_failed');
          return stored;
        case 'writeSettings':
          if (writeFails) throw PlatformException(code: 'network_write_failed');
          stored = (call.arguments as Map)['json'] as String;
          return null;
        case 'clearSettings':
          if (clearFails) throw PlatformException(code: 'network_clear_failed');
          stored = null;
          return null;
        default:
          fail('Méthode inattendue');
      }
    });
  });

  tearDown(() {
    messenger.setMockMethodCallHandler(channel, null);
    settings.dispose();
    debugDefaultTargetPlatformOverride = null;
  });

  group('Route bornée à la lecture', () {
    test(
      'installation sans réglage : aucune route proxy et aucune écriture',
      () async {
        await settings.load();
        expect(settings.config.enabled, isFalse);
        expect(settings.loadError, isFalse);
        expect(settings.proxyForUrl('https://video.example/live.m3u8'), isNull);
        expect(calls.map((call) => call.method), <String>['readSettings']);
      },
    );

    test('configuration présente mais coupée : connexion habituelle', () async {
      stored = relay(enabled: false).toJson();
      await settings.load();
      expect(settings.config.host, 'relay.example');
      expect(settings.proxyForUrl('https://video.example/live.ts'), isNull);
    });

    test('hôtes exacts, normalisés, sans élargissement à un suffixe', () async {
      stored = relay(sourceHosts: <String>['VIDEO.EXAMPLE.']).toJson();
      await settings.load();
      expect(
        settings.proxyForUrl('https://video.example/live.m3u8'),
        containsPair('host', 'relay.example'),
      );
      expect(
        settings.proxyForUrl('https://other.video.example/live.ts'),
        isNull,
      );
      expect(
        settings.proxyForUrl('https://video.example.attacker.invalid/x'),
        isNull,
      );
      expect(settings.proxyForUrl('https://other.example/live.ts'), isNull);
    });

    test(
      'l’instantané de route reste indépendant d’un réglage ultérieur',
      () async {
        await settings.save(relay());
        final snapshot = settings.proxyForUrl(
          'https://video.example/master.m3u8',
        );
        await settings.save(relay(host: 'new-relay.example'));
        expect(snapshot?['host'], 'relay.example');
        expect(
          settings.proxyForUrl('https://cdn.example/segment.ts')?['host'],
          'new-relay.example',
        );
      },
    );

    test(
      'boucle locale, IPv6 mappée, fichier et content restent locaux',
      () async {
        await settings.save(relay());
        for (final url in <String>[
          'http://127.0.0.1:12000/stream',
          'http://127.25.1.9/stream',
          'http://127.1/stream',
          'http://localhost/stream',
          'http://LOCALHOST.:12000/stream',
          'http://test.localhost/stream',
          'http://[::1]:12000/stream',
          'http://[0:0:0:0:0:0:0:1]/stream',
          'http://[::ffff:127.0.0.1]/stream',
          'http://[::ffff:7f00:1]/stream',
          'http://[::127.0.0.1]/stream',
          'http://2130706433/stream',
          'http://0x7f000001/stream',
          'http://0.0.0.0/stream',
          'http://[::]/stream',
          'file:///data/user/record.ts',
          'content://media/external/video/123',
        ]) {
          expect(settings.proxyForUrl(url), isNull, reason: url);
        }
        expect(settings.proxyForUrl('http://192.168.1.2/video.ts'), isNotNull);
        expect(settings.proxyForUrl('http://10.1.2.3/video.ts'), isNotNull);
        expect(settings.proxyForUrl('http://127.example/video.ts'), isNotNull);
      },
    );

    test(
      'autre plateforme : aucune lecture du stockage ni route ajoutée',
      () async {
        debugDefaultTargetPlatformOverride = TargetPlatform.windows;
        await settings.load();
        expect(calls, isEmpty);
        expect(settings.proxyForUrl('https://video.example/live.ts'), isNull);
        await expectLater(
          settings.save(relay()),
          throwsA(isA<PlatformException>()),
        );
      },
    );
  });

  group('Stockage protégé et cohérence', () {
    test('deux chargements simultanés font une seule lecture', () async {
      final reply = Completer<String?>();
      var reads = 0;
      messenger.setMockMethodCallHandler(channel, (call) {
        reads++;
        return reply.future;
      });
      final first = settings.load();
      final second = settings.load();
      reply.complete(relay().toJson());
      await Future.wait(<Future<void>>[first, second]);
      expect(reads, 1);
      expect(settings.config.enabled, isTrue);
      await settings.load();
      expect(reads, 1);
    });

    test(
      'fichier illisible : démarrage possible, route distante refusée',
      () async {
        readFails = true;
        await expectLater(settings.load(), completes);
        expect(settings.loadError, isTrue);
        expect(
          settings.proxyForUrl('https://video.example/live.ts'),
          <String, Object?>{'invalid': true},
        );
        expect(settings.proxyForUrl('http://127.0.0.1/local'), isNull);
        await settings.save(relay());
        expect(settings.loadError, isFalse);
        expect(
          settings.proxyForUrl('https://video.example/live.ts'),
          containsPair('host', 'relay.example'),
        );
      },
    );

    test('fichier JSON corrompu : aucun repli direct implicite', () async {
      stored = '{"password":"private-value",broken';
      await settings.load();
      expect(settings.loadError, isTrue);
      expect(
        settings.proxyForUrl('https://video.example/live.ts'),
        <String, Object?>{'invalid': true},
      );
    });

    test('échec d’écriture : ancienne route et révision conservées', () async {
      await settings.save(relay());
      final previous = settings.config;
      final revision = settings.revision;
      writeFails = true;
      await expectLater(
        settings.save(relay(host: 'replacement.example')),
        throwsA(isA<PlatformException>()),
      );
      expect(settings.config, same(previous));
      expect(settings.revision, revision);
      expect(
        settings.proxyForUrl('https://video.example/live.ts')?['host'],
        'relay.example',
      );
      // La file d'écritures continue après l'échec.
      writeFails = false;
      await settings.save(relay(enabled: false));
      expect(settings.config.enabled, isFalse);
    });

    test(
      'save puis reset concurrents : ordre durable et configuration effacée',
      () async {
        await Future.wait(<Future<void>>[
          settings.save(relay()),
          settings.reset(),
        ]);
        expect(stored, isNull);
        expect(settings.config.enabled, isFalse);
        expect(settings.revision, 2);
        expect(calls.map((call) => call.method), <String>[
          'readSettings',
          'writeSettings',
          'clearSettings',
        ]);
      },
    );

    test('échec d’effacement ne désactive pas une route enregistrée', () async {
      await settings.save(relay());
      clearFails = true;
      await expectLater(settings.reset(), throwsA(isA<PlatformException>()));
      expect(settings.config.enabled, isTrue);
      expect(stored, isNotNull);
    });
  });

  group('Validation des saisies et secrets', () {
    test('refuse URL, port dans hôte et injection de directives proxy', () {
      for (final host in <String>[
        'https://proxy.example',
        'proxy.example:8080',
        'proxy.example; DIRECT',
        'user:password@proxy.example',
        'proxy.example/path',
        'proxy.example\nDIRECT',
        '*.proxy.example',
        'proxy..example',
        '-proxy.example',
        '127.1',
      ]) {
        expect(() => relay(host: host), throwsFormatException, reason: host);
      }
      expect(relay(host: '[2001:db8::8]').host, '2001:db8:0:0:0:0:0:8');
      expect(relay(host: 'Proxy.Example.').host, 'proxy.example');
      for (final port in <int>[0, -1, 65536]) {
        expect(
          () => PlaybackNetworkConfig(
            enabled: true,
            host: 'relay.example',
            port: port,
          ),
          throwsFormatException,
        );
      }
    });

    test(
      'refuse credentials non sérialisables en Basic sans révéler le secret',
      () {
        for (final username in <String>['name:part', 'name\npart', '']) {
          expect(
            () => PlaybackNetworkConfig(
              enabled: true,
              host: 'relay.example',
              username: username,
              password: 'private-value',
            ),
            throwsA(
              isA<FormatException>().having(
                (error) => error.toString(),
                'message sans secret',
                isNot(contains('private-value')),
              ),
            ),
          );
        }
        expect(relay().toString(), isNot(contains('private-value')));
        expect(relay().toString(), isNot(contains('viewer')));
      },
    );

    test('schéma strict : version, booléen, port et liste d’hôtes', () {
      final valid = jsonDecode(relay().toJson()) as Map<String, dynamic>;
      for (final change in <Map<String, dynamic>>[
        <String, dynamic>{'version': 2},
        <String, dynamic>{'enabled': 'true'},
        <String, dynamic>{'port': 3128.5},
        <String, dynamic>{
          'sourceHosts': <int>[1],
        },
        <String, dynamic>{
          'sourceHosts': <String>['https://video.example'],
        },
      ]) {
        expect(
          () => PlaybackNetworkConfig.fromJson(
            jsonEncode(<String, dynamic>{...valid, ...change}),
          ),
          throwsFormatException,
        );
      }
      final roundTrip = PlaybackNetworkConfig.fromJson(relay().toJson());
      expect(roundTrip.password, 'private-value');
      expect(roundTrip.username, 'viewer');
      expect(
        roundTrip.proxyForUrl('https://video.example/live.ts'),
        containsPair('port', 3128),
      );
    });
  });

  testWidgets(
    'édition tactile et D-pad : conserve le secret sans le recopier',
    (tester) async {
      GoogleFonts.config.allowRuntimeFetching = false;
      tester.view.devicePixelRatio = 1;
      tester.view.physicalSize = const Size(1200, 1800);
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      await PlaybackNetworkSettings.instance.save(relay());
      await tester.pumpWidget(const MaterialApp(home: PlaybackNetworkScreen()));
      await tester.pumpAndSettle();
      final host = find.byKey(const ValueKey<String>('playback-network-host'));
      final port = find.byKey(const ValueKey<String>('playback-network-port'));
      final password = find.byKey(
        const ValueKey<String>('playback-network-password'),
      );
      expect(tester.widget<TextFormField>(password).controller!.text, isEmpty);
      expect(find.text('private-value'), findsNothing);
      await tester.enterText(host, 'new-relay.example');
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);
      await tester.pumpAndSettle();
      final editablePort = find.descendant(
        of: port,
        matching: find.byType(EditableText),
      );
      expect(
        tester.widget<EditableText>(editablePort).focusNode.hasFocus,
        isTrue,
      );
      await tester.ensureVisible(find.text('Save'));
      await tester.tap(find.text('Save'));
      await tester.pumpAndSettle();
      final saved = PlaybackNetworkConfig.fromJson(stored!);
      expect(saved.host, 'new-relay.example');
      expect(saved.password, 'private-value');
      expect(saved.enabled, isTrue);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pumpAndSettle();
      await PlaybackNetworkSettings.instance.reset();
      // Le binding vérifie ses variables de debug avant le tearDown général.
      debugDefaultTargetPlatformOverride = null;
    },
  );
}
