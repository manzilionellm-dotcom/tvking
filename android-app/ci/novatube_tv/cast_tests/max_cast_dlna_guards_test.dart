// Tests autonomes du transport UPnP. Uniquement HTTP en boucle locale.
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/cast/data/upnp_av_transport.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';

const marker = 'private-test-marker';
const stream = 'http://127.0.0.1:1/sample.ts?token=$marker';

String state(String value, {String status = 'OK'}) =>
    '<r:GetTransportInfoResponse xmlns:r="urn:schemas-upnp-org:service:AVTransport:1">'
    '<r:CurrentTransportState>$value</r:CurrentTransportState>'
    '<r:CurrentTransportStatus>$status</r:CurrentTransportStatus>'
    '</r:GetTransportInfoResponse>';

String fault(String code, String desc) =>
    '<soap:Fault><faultstring>UPnPError</faultstring><detail>'
    '<p:UPnPError xmlns:p="urn:schemas-upnp-org:control-1-0">'
    '<p:errorCode>$code</p:errorCode>'
    '<p:errorDescription>$desc</p:errorDescription>'
    '</p:UPnPError></detail></soap:Fault>';

typedef Response = (int, String);
void main() {
  late HttpServer server;
  late UpnpAvTransport t;
  final actions = <String>[];
  late Response Function(String action) reply;
  setUp(() async {
    actions.clear();
    reply = (_) => (200, '');
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    t = UpnpAvTransport(CastDevice(
        id: marker,
        name: marker,
        kind: CastDeviceKind.dlna,
        host: '127.0.0.1',
        port: server.port,
        controlUrl: 'http://127.0.0.1:${server.port}/$marker'));
    server.listen((request) async {
      final action = request.headers
          .value('soapaction')!
          .split('#')
          .last
          .replaceAll('"', '');
      await request.drain<void>();
      actions.add(action);
      final (status, body) = reply(action);
      final resp = request.response;
      resp.statusCode = status;
      resp.headers.contentType = ContentType('text', 'xml', charset: 'utf-8');
      if (body.isNotEmpty) {
        resp.write(
            '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>$body</soap:Body></soap:Envelope>');
      }
      await resp.close();
    });
  });
  tearDown(() async {
    await server.close(force: true);
  });
  for (final status in [200, 500]) {
    test(
        '701 localisé avec préfixes XML et statut $status, seconde tentative unique',
        () async {
      var playing = false;
      var sets = 0;
      reply = (action) {
        if (action == 'SetAVTransportURI' && ++sets == 1) {
          return (status, fault('701', 'Transition indisponible'));
        }
        if (action == 'GetTransportInfo') {
          return (200, state(playing ? 'PLAYING' : 'STOPPED'));
        }
        if (action == 'Play') playing = true;
        return (200, '');
      };
      await t.playStream(streamUrl: stream);
      expect(sets, 2);
      expect(actions.where((a) => a == 'Stop'), hasLength(2));
      expect(actions.where((a) => a == 'Play'), hasLength(1));
    });
    test('Faute $status sur Pause, aucun secret dans les traces et erreurs',
        () async {
      final logs = <String?>[];
      final old = debugPrint;
      debugPrint = (s, {wrapWidth}) => logs.add(s);
      addTearDown(() => debugPrint = old);
      reply = (_) => (status, fault('701', stream));
      await expectLater(
          t.pause(),
          throwsA(isA<Exception>().having((e) => e.toString(), 'diagnostic',
              allOf(contains('code UPnP 701'), isNot(contains(marker))))));
      expect(actions, ['Pause']);
      expect(logs.join(), isNot(contains(marker)));
    });
  }
  test('Un code distinct prime sur un texte trompeur, aucune relance 701',
      () async {
    reply = (a) => a == 'GetTransportInfo'
        ? (200, state('STOPPED'))
        : a == 'SetAVTransportURI'
            ? (500, fault('716', 'Transition not available'))
            : (200, '');
    await expectLater(
        t.playStream(streamUrl: stream),
        throwsA(isA<Exception>()
            .having((e) => e.toString(), 'code', contains('716'))));
    expect(actions.where((a) => a == 'SetAVTransportURI'), hasLength(1));
    expect(actions, isNot(contains('Play')));
  });
  test('Pause et reprise confirmées après changement asynchrone', () async {
    int reads = 0;
    reply = (a) => a == 'GetTransportInfo'
        ? (
            200,
            state([
              'PLAYING',
              'PAUSED_PLAYBACK',
              'TRANSITIONING',
              'PLAYING'
            ][reads++])
          )
        : (200, '');
    await t.pause();
    await t.resume();
    expect(actions, [
      'Pause',
      'GetTransportInfo',
      'GetTransportInfo',
      'Play',
      'GetTransportInfo',
      'GetTransportInfo'
    ]);
  });
  test('Pause sans effet, aucun succès', () async {
    reply = (a) => (200, a == 'GetTransportInfo' ? state('PLAYING') : '');
    await expectLater(t.pause(), throwsA(isA<Exception>()));
    expect(actions.where((a) => a == 'Pause'), hasLength(1));
    expect(
        actions.where((a) => a == 'GetTransportInfo').length, greaterThan(1));
  });
  test('Reprise sans effet, aucun succès', () async {
    reply =
        (a) => (200, a == 'GetTransportInfo' ? state('PAUSED_PLAYBACK') : '');
    await expectLater(t.resume(), throwsA(isA<Exception>()));
    expect(actions.where((a) => a == 'Play'), hasLength(1));
    expect(
        actions.where((a) => a == 'GetTransportInfo').length, greaterThan(1));
  });
  test('Alias PAUSED et réponses de commande vides acceptés si confirmés',
      () async {
    reply = (a) => (200, a == 'GetTransportInfo' ? state(' paused ') : '');
    await t.pause();
    expect(actions, ['Pause', 'GetTransportInfo']);
  });
  test('Un faux état PLAYING avec faute ou statut en erreur reste inconnu',
      () async {
    for (final xml in [
      fault('716', marker) + state('PLAYING'),
      state('PLAYING', status: 'ERROR_OCCURRED'),
      state(marker)
    ]) {
      reply = (_) => (200, xml);
      expect(await t.currentTransportState(), isNull);
    }
  });
  test(
      'Session périmée, aucune commande implicite mais arrêt explicite possible',
      () async {
    t.stillCurrent = () => false;
    await expectLater(t.playStream(streamUrl: stream), throwsStateError);
    await expectLater(t.resume(), throwsStateError);
    expect(actions, isEmpty);
    await t.stop();
    expect(actions, ['Stop']);
  });
  test('Annulation après erreur 701, ne coupe pas la session suivante',
      () async {
    var active = true;
    t.stillCurrent = () => active;
    reply = (a) {
      if (a == 'SetAVTransportURI') {
        active = false;
        return (500, fault('701', 'Transition indisponible'));
      }
      return (200, a == 'GetTransportInfo' ? state('STOPPED') : '');
    };
    await expectLater(t.playStream(streamUrl: stream), throwsStateError);
    expect(actions, ['Stop', 'GetTransportInfo', 'SetAVTransportURI']);
  });
  test('Erreur réseau locale, aucune URL dans le diagnostic', () async {
    await server.close(force: true);
    await expectLater(
        t.pause(),
        throwsA(isA<Exception>().having((e) => e.toString(), 'message',
            allOf(isNot(contains(marker)), isNot(contains('127.0.0.1'))))));
  });
}
