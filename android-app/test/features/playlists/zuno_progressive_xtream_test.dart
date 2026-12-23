import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/features/profiles/data/active_profile.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
import 'package:tv_king/features/playlists/domain/open_source_input.dart';

/// Le réseau rend la première tranche puis attend le signal du test.
class _Compte extends http.BaseClient {
  _Compte({this.invalide = false});
  final bool invalide;
  final connecte = Completer<void>();
  final continuer = Completer<void>();
  int catalogues = 0;

  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    if (request.url.path == '/get.php') {
      return http.StreamedResponse(const Stream.empty(), 884);
    }
    final action = request.url.queryParameters['action'];
    Stream<List<int>> reponse() async* {
      if (action == 'get_live_streams') {
        catalogues++;
        final lignes = List.generate(
          180,
          (i) => jsonEncode({
            'stream_id': i + 1,
            'name': 'Chaîne $i',
            'category_id': '1',
          }),
        );
        yield utf8.encode('[${lignes.join(',')},');
        connecte.complete();
        await continuer.future;
        yield utf8.encode(
          invalide
              ? 'erreur'
              : '{"stream_id":181,"name":"Fin","category_id":"1"}]',
        );
      } else if (action == 'get_live_categories') {
        yield utf8.encode('[{"category_id":"1","category_name":"Groupe"}]');
      } else {
        yield utf8.encode(
          '{"user_info":{"auth":1,"status":"Active"},"server_info":{}}',
        );
      }
    }

    return http.StreamedResponse(reponse(), 200);
  }
}

const progressive = bool.fromEnvironment('ZUNO_LAB_PROGRESSIVE_XTREAM');
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory dossier;
  final repo = PlaylistRepository.instance;
  setUp(() async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    AppPlatform.configureZuno(isAndroidHandset: false);
    SharedPreferences.setMockInitialValues(<String, Object>{});
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfi;
    dossier = await Directory.systemTemp.createTemp('premier-catalogue');
    PlaylistDatabase.debugFilePath = '${dossier.path}/base.db';
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    PlaylistRepository.mergeAllPlaylists = true;
    await repo.initialize();
  });
  tearDown(() async {
    await PlaylistDatabase.instance.closeForTesting();
    await dossier.delete(recursive: true);
    PlaylistDatabase.debugFilePath = null;
    PlaylistRepository.mergeAllPlaylists = false;
    AppPlatform.isZuno = false;
    AppPlatform.isTv = false;
    debugDefaultTargetPlatformOverride = null;
  });

  for (final invalide in [false, true]) {
    test(
      invalide
          ? 'retrait du premier lot si la fin est invalide'
          : 'premières chaînes avant la fin du réseau, une seule requête',
      () async {
        final source = OpenSourceInput.playlistLink(
          'http://exemple.invalid/get.php?username=test&password=test&type=m3u_plus',
        ).draft!;
        expect(source.kind, OpenSourceKind.xtream);
        final compte = _Compte(invalide: invalide);
        final premierLot = Completer<void>();
        Future<bool>? verdict;
        final ajout = repo.addXtreamPlaylist(
          name: 'Essai',
          serverUrl: source.serverUrl!,
          username: source.username!,
          password: source.password!,
          httpClient: compte,
          onFirstChannels: premierLot.complete,
        );
        final resultat = invalide ? expectLater(ajout, throwsException) : ajout;
        await compte.connecte.future.timeout(const Duration(seconds: 5));
        try {
          if (progressive) {
            await premierLot.future.timeout(const Duration(seconds: 5));
            expect(await repo.getAllChannels(), isEmpty);
            expect(repo.currentChannels.first.category, 'Groupe');
            verdict = repo.provisionalXtreamResult(repo.currentChannels.first);
            expect(verdict, isNotNull);
            expect(repo.currentChannels.length, inInclusiveRange(1, 48));
          } else {
            expect(premierLot.isCompleted, isFalse);
            expect(repo.currentChannels, isEmpty);
          }
        } finally {
          compte.continuer.complete();
        }
        await resultat;
        if (progressive) expect(await verdict!, !invalide);
        expect(premierLot.isCompleted, progressive);
        expect(compte.catalogues, 1);
        expect(repo.currentChannels, hasLength(invalide ? 0 : 181));
        expect(await repo.getAllPlaylists(), hasLength(invalide ? 0 : 1));
      },
    );
  }

  test(
    'un changement de profil retire le lot en mémoire immédiatement',
    () async {
      final compte = _Compte(invalide: true);
      final ready = Completer<void>();
      final owner = ActiveProfile.instance.id;
      final failed = expectLater(
        repo.addXtreamPlaylist(
          name: 'Profil',
          serverUrl: 'http://exemple.invalid',
          username: 'a',
          password: 'b',
          httpClient: compte,
          onFirstChannels: ready.complete,
        ),
        throwsException,
      );
      try {
        await ready.future.timeout(const Duration(seconds: 5));
        ActiveProfile.instance.set('secondaire');
        expect(repo.currentChannels, isEmpty);
      } finally {
        compte.continuer.complete();
        await failed;
        ActiveProfile.instance.set(owner);
        await repo.initialize();
      }
      expect(repo.currentChannels, isEmpty);
      expect(await repo.getAllPlaylists(), isEmpty);
    },
    skip: !progressive,
  );

  test(
      'la fin valide reste réservée au propriétaire après un changement de profil',
      () async {
    final compte = _Compte();
    final ready = Completer<void>();
    final owner = ActiveProfile.instance.id;
    final emissionsEtrangeres = <int>[];
    final sub = repo.channelsStream.listen((channels) {
      if (ActiveProfile.instance.id != owner)
        emissionsEtrangeres.add(channels.length);
    });
    try {
      final ajout = repo.addXtreamPlaylist(
        name: 'Privée',
        serverUrl: 'http://exemple.invalid',
        username: 'a',
        password: 'b',
        httpClient: compte,
        onFirstChannels: ready.complete,
        ownerProfileId: owner,
      );
      try {
        await ready.future.timeout(const Duration(seconds: 5));
        ActiveProfile.instance.set('secondaire');
        expect(repo.currentChannels, isEmpty);
      } finally {
        compte.continuer.complete();
      }
      await ajout;
      await Future<void>.delayed(Duration.zero);
      expect(emissionsEtrangeres.where((n) => n > 0), isEmpty);
      expect(await repo.getAllChannels(), isEmpty);
      expect(repo.currentChannels, isEmpty);
    } finally {
      await sub.cancel();
      ActiveProfile.instance.set(owner);
      await repo.initialize();
    }
    expect(repo.currentChannels, hasLength(181));
  }, skip: !progressive);

  test('le handset ouvre les premières chaînes du presse-papiers avant la fin du catalogue', () async {
    AppPlatform.configureZuno(isAndroidHandset: true);
    final compte = _Compte();
    final ready = Completer<void>();
    const handset = String.fromEnvironment('ZUNO_EDITION') == 'handset';
    final draft = OpenSourceInput.clipboardPlaylist(
      'http://exemple.invalid/get.php?username=a&password=b&type=m3u_plus&output=ts',
    )!;
    final ajout = repo.importClipboardPlaylist(
      draft, 'Téléphone', httpClient: compte, onFirstChannels: ready.complete,
    );
    await compte.connecte.future.timeout(const Duration(seconds: 5));
    try {
      if (handset && progressive) {
        await ready.future.timeout(const Duration(seconds: 5));
        expect(repo.currentChannels, hasLength(48));
        expect(await repo.getAllChannels(), isEmpty);
      } else {
        expect(ready.isCompleted, isFalse);
      }
    } finally {
      compte.continuer.complete();
    }
    await ajout;
    expect(compte.catalogues, 1);
    expect(ready.isCompleted, handset && progressive);
    expect(repo.currentChannels, hasLength(181));
  });
}
