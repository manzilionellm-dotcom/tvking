// Le lecteur NovaTube est gratuit, indépendamment de la licence Atlas.
// Les réponses du panel sont factices : aucun serveur ni lien privé appelé.
// Lancer aussi sans NOVATUBE_TV pour protéger les autres éditions.
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/app/novatube_tv_edition.dart';
import 'package:tv_king/features/device/data/novatube_identity.dart';
import 'package:tv_king/features/subscription/data/novatube_atlas.dart';
import 'package:tv_king/features/subscription/data/subscription_backend.dart';
import 'package:tv_king/features/subscription/data/subscription_state.dart';
import 'package:tv_king/features/tv/presentation/tv_app.dart';

const int _day = 24 * 60 * 60 * 1000;
const String _rawMac = '0123456789AB';

Map<String, Object> _preferences({String block = '', bool expired = false}) {
  final int now = DateTime.now().millisecondsSinceEpoch;
  return <String, Object>{
    'subscription.first_launch_ms': now - (expired ? 20 * _day : 0),
    'subscription.block': block,
    if (expired) 'subscription.trial_until_ms': now - _day,
    NovatubeIdentity.kRawKey: _rawMac,
    NovatubeIdentity.kDeviceKeyKey: 'a' * 64,
  };
}

Map<String, Object?> _serverState(String status, {bool paid = false}) {
  final int now = DateTime.now().millisecondsSinceEpoch;
  final bool open = status == 'active';
  return <String, Object?>{
    'ok': true,
    'status': status,
    'active': open,
    'playback_allowed': open,
    'access_kind': open ? (paid ? 'paid' : 'trial') : 'none',
    'plan': paid ? 'yearly' : 'trial10',
    'expires_at': now + (status == 'expired' ? -_day : 10 * _day),
    'server_now': now,
    // Aucun droit distant n'est inventé par le lecteur gratuit.
    'sources_ok': false,
    'source_rev': 7,
    'sources': <Object?>[],
  };
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final SubscriptionState state = SubscriptionState.instance;
  final originalFactory = NovatubeAtlas.clientFactory;
  final String originalBase = NovatubeAtlas.baseUrl;
  late List<http.Request> requests;
  late http.Response Function(http.Request) reply;

  setUp(() async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    await state.resetForTesting();
    SharedPreferences.setMockInitialValues(_preferences());
    NovatubeIdentity.instance.resetForTesting();
    NovatubeAtlas.instance.resetForTesting();
    NovatubeAtlas.baseUrl = 'https://atlas.test';
    requests = <http.Request>[];
    reply = (_) => throw http.ClientException('Hors ligne simulé');
    NovatubeAtlas.clientFactory = () =>
        MockClient((http.Request request) async {
          requests.add(request);
          return reply(request);
        });
  });

  tearDown(() {
    NovatubeAtlas.clientFactory = originalFactory;
    NovatubeAtlas.baseUrl = originalBase;
    NovatubeAtlas.instance.resetForTesting();
  });

  test(
    'Nova attend les préférences locales, pas une activation réseau',
    () async {
      expect(state.isLoaded, isFalse);
      expect(state.canUsePlayer, !kNovatubeTv);
      expect(TvGate.canShowHome(hasOwnList: true), !kNovatubeTv);
      await state.initialize();
      expect(state.isLoaded, isTrue);
      expect(state.canUsePlayer, isTrue);
      expect(state.shouldBlockUser, isFalse);
      expect(TvGate.canShowHome(hasOwnList: true), isTrue);
      expect(TvGate.canShowHome(hasOwnList: false), !kNovatubeTv);
      expect(requests, isEmpty);
      expect(state.remote, RemoteSubscriptionStatus.unknown);
      expect(
        state.status,
        kNovatubeTv
            ? SubscriptionStatus.unknown
            : SubscriptionStatus.trialActive,
      );
    },
  );

  test(
    'un essai expiré en cache bloque seulement les autres éditions',
    () async {
      SharedPreferences.setMockInitialValues(_preferences(expired: true));
      await state.initialize();
      expect(state.status, SubscriptionStatus.trialExpired);
      expect(state.canUsePlayer, kNovatubeTv);
      expect(state.shouldBlockUser, !kNovatubeTv);
      expect(TvGate.canShowHome(hasOwnList: true), kNovatubeTv);
      expect(TvGate.canShowHome(hasOwnList: false), isFalse);
      expect(state.remote.paid, isFalse);
      expect(requests, isEmpty);
    },
  );

  for (final String block in <String>['frozen', 'banned']) {
    test(
      'blocage $block conservé après lecture du cache, même essai expiré',
      () async {
        SharedPreferences.setMockInitialValues(
          _preferences(block: block, expired: true),
        );
        await state.initialize();
        expect(
          state.status,
          block == 'banned'
              ? SubscriptionStatus.banned
              : SubscriptionStatus.frozen,
        );
        expect(state.canUsePlayer, isFalse);
        expect(state.shouldBlockUser, isTrue);
        expect(TvGate.canShowHome(hasOwnList: true), isFalse);
        expect(requests, isEmpty);
      },
    );
  }

  group('Nova : droit du lecteur séparé des réponses authentifiées Atlas', () {
    for (final String status in <String>[
      'inactive',
      'expired',
      'active',
      'frozen',
      'disabled',
      'banned',
    ]) {
      test(
        'état $status : licence honnête et blocages explicites préservés',
        () async {
          reply = (_) => http.Response(jsonEncode(_serverState(status)), 200);
          await state.initialize();
          expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
          final bool blocked = <String>{
            'frozen',
            'disabled',
            'banned',
          }.contains(status);
          expect(state.canUsePlayer, !blocked);
          expect(state.shouldBlockUser, blocked);
          expect(TvGate.canShowHome(hasOwnList: true), !blocked);
          expect(TvGate.canShowHome(hasOwnList: false), isFalse);
          expect(state.remote.paid, isFalse);
          expect(state.remote.expired, status == 'expired');
          expect(state.remote.pending, status == 'inactive');
          expect(state.remote.sourceRev, isNull);
          expect(NovatubeAtlas.instance.servedSources, isNull);
          expect(requests.single.url.path, '/api/novatube4k/register');
          expect(requests.single.headers['X-Device-Key'], 'a' * 64);
          expect(jsonDecode(requests.single.body), <String, Object>{
            'raw_mac': _rawMac,
          });
        },
      );
    }

    test('une licence payée reste payée, sans modifier l’identité', () async {
      reply = (_) =>
          http.Response(jsonEncode(_serverState('active', paid: true)), 200);
      final String code = await NovatubeIdentity.instance.mac;
      await state.initialize();
      expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
      expect(state.status, SubscriptionStatus.paid);
      expect(state.remote.paid, isTrue);
      expect(state.canUsePlayer, isTrue);
      expect(await NovatubeIdentity.instance.mac, code);
      expect(await NovatubeIdentity.instance.rawMac, _rawMac);
      expect(await NovatubeIdentity.instance.deviceKey, 'a' * 64);
    });

    test(
      'hors ligne dès le démarrage : ancien essai expiré utilisable',
      () async {
        SharedPreferences.setMockInitialValues(_preferences(expired: true));
        await state.initialize();
        expect(await state.refreshRemote(), RemoteSyncOutcome.offline);
        expect(state.syncHint, 'offline');
        expect(state.status, SubscriptionStatus.trialExpired);
        expect(state.remote.paid, isFalse);
        expect(state.canUsePlayer, isTrue);
        expect(state.shouldBlockUser, isFalse);
        expect(TvGate.canShowHome(hasOwnList: true), isTrue);
      },
    );

    for (final String status in <String>['frozen', 'banned']) {
      test(
        '$status reçu puis panne et redémarrage : blocage conservé',
        () async {
          reply = (_) => http.Response(jsonEncode(_serverState(status)), 200);
          await state.initialize();
          expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
          reply = (_) => throw http.ClientException('Hors ligne simulé');
          expect(await state.refreshRemote(), RemoteSyncOutcome.offline);
          expect(state.canUsePlayer, isFalse);
          // Oublier la mémoire du processus puis relire les mêmes préférences.
          await state.resetForTesting();
          expect(state.canUsePlayer, isFalse);
          await state.initialize();
          expect(state.canUsePlayer, isFalse);
          expect(state.shouldBlockUser, isTrue);
        },
      );

      test(
        '$status puis conflit de clé : seul un vrai état peut lever le blocage',
        () async {
          reply = (_) => http.Response(jsonEncode(_serverState(status)), 200);
          await state.initialize();
          expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
          reply = (_) => http.Response(
            jsonEncode(<String, Object?>{
              'ok': false,
              'error': 'device_key_conflict',
              'recovery': <String, Object>{
                'status': 'pending',
                'code': '482913',
              },
            }),
            409,
          );
          expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
          expect(state.canUsePlayer, isFalse);
          expect(state.shouldBlockUser, isTrue);
          expect(TvGate.canShowHome(hasOwnList: true), isFalse);
          expect(state.syncHint, status);
          expect(NovatubeAtlas.instance.recoveryCode.value, '482913');
          expect(
            (await SharedPreferences.getInstance()).getString(
              'subscription.block',
            ),
            status,
          );

          // Une réponse authentifiée inactive ne demande plus de licence,
          // et confirme aussi que le blocage explicite a été levé.
          reply = (_) =>
              http.Response(jsonEncode(_serverState('inactive')), 200);
          expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
          expect(NovatubeAtlas.instance.recoveryCode.value, isNull);
          expect(state.remote.pending, isTrue);
          expect(state.remote.paid, isFalse);
          expect(state.canUsePlayer, isTrue);
          expect(TvGate.canShowHome(hasOwnList: true), isTrue);
          expect(
            (await SharedPreferences.getInstance()).getString(
              'subscription.block',
            ),
            isEmpty,
          );
        },
      );

      for (final bool malformed in <bool>[false, true]) {
        test(
          '$status puis 409 avec assistance ${malformed ? 'malformée' : 'absente'} : blocage conservé',
          () async {
            reply = (_) => http.Response(jsonEncode(_serverState(status)), 200);
            await state.initialize();
            expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
            reply = (_) => http.Response(
              jsonEncode(<String, Object?>{
                'ok': false,
                'error': 'device_key_conflict',
                if (malformed)
                  'recovery': <String, Object>{
                    'status': 'pending',
                    'code': 482913,
                  },
              }),
              409,
            );
            expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
            expect(NovatubeAtlas.instance.recoveryCode.value, isNull);
            expect(state.remote.status, status);
            expect(state.canUsePlayer, isFalse);
            expect(state.shouldBlockUser, isTrue);
            expect(TvGate.canShowHome(hasOwnList: true), isFalse);
            expect(
              (await SharedPreferences.getInstance()).getString(
                'subscription.block',
              ),
              status,
            );

            // L'absence de code d'assistance ne bloque pas une vraie levée
            // du blocage reçue ensuite par une réponse authentifiée.
            reply = (_) =>
                http.Response(jsonEncode(_serverState('inactive')), 200);
            expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
            expect(state.remote.pending, isTrue);
            expect(state.remote.paid, isFalse);
            expect(state.canUsePlayer, isTrue);
            expect(TvGate.canShowHome(hasOwnList: true), isTrue);
            expect(
              (await SharedPreferences.getInstance()).getString(
                'subscription.block',
              ),
              isEmpty,
            );
          },
        );
      }
    }

    test(
      'conflit de clé : lecteur gratuit mais sources distantes non autorisées',
      () async {
        reply = (_) => http.Response(
          jsonEncode(<String, Object?>{
            'ok': false,
            'error': 'device_key_conflict',
            'recovery': <String, Object>{'status': 'pending', 'code': '482913'},
          }),
          409,
        );
        await state.initialize();
        expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
        expect(state.remote, RemoteSubscriptionStatus.unknown);
        expect(state.status, SubscriptionStatus.unknown);
        expect(state.syncHint, isNull);
        expect(state.remote.paid, isFalse);
        expect(state.canUsePlayer, isTrue);
        expect(NovatubeAtlas.instance.servedSources, isNull);
        expect(NovatubeAtlas.instance.recoveryCode.value, '482913');
        expect(await NovatubeIdentity.instance.deviceKey, 'a' * 64);
        expect(requests.single.url.path, '/api/novatube4k/register');
      },
    );

    test(
      '409 avant initialize : le blocage banned en préférences est conservé',
      () async {
        SharedPreferences.setMockInitialValues(_preferences(block: 'banned'));
        reply = (_) => http.Response(
          jsonEncode(<String, Object?>{
            'ok': false,
            'error': 'device_key_conflict',
          }),
          409,
        );
        expect(state.isLoaded, isFalse);
        expect(await state.refreshRemote(), RemoteSyncOutcome.applied);
        expect(state.remote, RemoteSubscriptionStatus.unknown);
        expect(state.syncHint, isNull);
        expect(state.canUsePlayer, isFalse);
        expect(
          (await SharedPreferences.getInstance()).getString(
            'subscription.block',
          ),
          'banned',
        );

        await state.initialize();
        expect(state.isLoaded, isTrue);
        expect(state.status, SubscriptionStatus.banned);
        expect(state.shouldBlockUser, isTrue);
        expect(state.canUsePlayer, isFalse);
        expect(TvGate.canShowHome(hasOwnList: true), isFalse);
      },
    );
  }, skip: kNovatubeTv ? false : 'Contrat Atlas propre à NovaTube');
}
