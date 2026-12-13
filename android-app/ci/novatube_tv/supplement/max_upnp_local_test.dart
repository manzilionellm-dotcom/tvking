// Banc MAX de contrôle UPnP. Un vrai serveur HTTP de boucle locale émule
// le récepteur, sans téléchargement de média, multicast, box ni rendu vidéo.
// Les délais correspondent UNIQUEMENT aux échanges SOAP sur le même hôte.
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/cast/data/upnp_av_transport.dart';
import 'package:tv_king/features/cast/domain/cast_device.dart';
import 'package:xml/xml.dart';

// Les mocks HTTP du binding Flutter n'exercent pas les sockets ni les
// redirections. Autoriser seulement la cible synthétique sur 127.0.0.1.
class _LocalOnly extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      super.createHttpClient(context)
        ..findProxy = (uri) {
          if (uri.host != '127.0.0.1')
            throw StateError('non_local_destination');
          return 'DIRECT';
        };
}

class _Renderer {
  _Renderer(this.server) {
    server.listen(_receive);
  }

  final HttpServer server;
  String mode = 'normal';
  String state = 'STOPPED';
  String? media;
  String? title;
  bool current = true;
  int redirected = 0;
  int malformed = 0;
  int transitionCount = 0;
  int connections = 0;
  final actions = <String>[];
  String get address => 'http://127.0.0.1:${server.port}';
  String channel(int n) => '$address/test/$n.ts?r=1&n=$n';

  UpnpAvTransport open() =>
      UpnpAvTransport(
          CastDevice(
            id: 'loopback',
            name: 'Test',
            kind: CastDeviceKind.dlna,
            host: '127.0.0.1',
            port: server.port,
            controlUrl: '$address/control',
          ),
        )
        ..soapTimeout = const Duration(seconds: 2)
        ..stillCurrent = () => current;

  Future<void> _receive(HttpRequest req) async {
    final res = req.response;
    connections++;
    try {
      final body = await utf8.decoder.bind(req).join();
      if (req.uri.path != '/control') {
        redirected++;
        res.statusCode = 404;
        return;
      }
      final action = (req.headers.value('soapaction') ?? '')
          .split('#')
          .last
          .replaceAll('"', '');
      actions.add(action);
      final doc = XmlDocument.parse(body);
      final matches = doc.descendants.whereType<XmlElement>().where(
        (e) => e.name.local == action,
      );
      if (req.method != 'POST' || matches.length != 1) {
        throw StateError('bad_soap');
      }
      res.headers.contentType = ContentType('text', 'xml', charset: 'utf-8');
      String payload = '';
      switch (action) {
        case 'Stop':
          state = 'STOPPED';
          media = null;
          title = null;
          break;
        case 'SetAVTransportURI':
          if (mode == 'redirect') {
            res.statusCode = HttpStatus.seeOther;
            res.headers.set(HttpHeaders.locationHeader, '$address/forbidden');
            return;
          }
          if (mode == 'reject') {
            res.statusCode = 500;
            res.write(
              '<fault><errorDescription>refused</errorDescription></fault>',
            );
            return;
          }
          media = doc.findAllElements('CurrentURI').single.innerText;
          final meta = doc
              .findAllElements('CurrentURIMetaData')
              .single
              .innerText;
          final detail = XmlDocument.parse(meta);
          title = detail.descendants
              .whereType<XmlElement>()
              .singleWhere((e) => e.name.local == 'title')
              .innerText;
          if (detail.findAllElements('res').single.innerText != media) {
            throw StateError('didl_mismatch');
          }
          if (mode == 'cancel') current = false;
          break;
        case 'Play':
          if (media == null) throw StateError('no_media');
          state = switch (mode) {
            'stopped' => 'STOPPED',
            'silent' => 'UNKNOWN',
            'paused' => 'PAUSED_PLAYBACK',
            'transition' => 'TRANSITIONING',
            _ => 'PLAYING',
          };
          break;
        case 'Pause':
          state = 'PAUSED_PLAYBACK';
          break;
        case 'GetTransportInfo':
          if (state != 'UNKNOWN') {
            payload = '<CurrentTransportState>$state</CurrentTransportState>';
          }
          if (state == 'TRANSITIONING') {
            transitionCount++;
            state = 'PLAYING';
          }
          break;
        default:
          throw StateError('unknown_command');
      }
      res.write(
        '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
        '<s:Body><u:${action}Response xmlns:u="urn:schemas-upnp-org:service:AVTransport:1">'
        '$payload</u:${action}Response></s:Body></s:Envelope>',
      );
    } catch (_) {
      malformed++;
      res.statusCode = 400;
    } finally {
      await res.close();
    }
  }
}

void main() {
  test(
    'MAX • vrai HTTP local, états SOAP simulés, aucun décodage vidéo',
    () async {
      await HttpOverrides.runWithHttpOverrides(() async {
        final box = _Renderer(
          await HttpServer.bind(InternetAddress.loopbackIPv4, 0),
        );
        final rows = <Map<String, Object?>>[];
        const title = 'Alpha & Bravo <Test>';
        const order = [
          'Stop',
          'GetTransportInfo',
          'SetAVTransportURI',
          'GetTransportInfo',
          'Play',
          'GetTransportInfo',
        ];
        final phases = ['commande_initiale', 'changement'];
        const faults = [
          'stopped',
          'silent',
          'paused',
          'reject',
          'redirect',
          'cancel',
          'transition',
        ];
        final output = Platform.environment['NOVATUBE_UPNP_JSON'];
        void save() {
          final summary = <String, Object>{};
          for (final phase in phases) {
            final own = rows.where((r) => r['case'] == phase).toList();
            final times =
                own
                    .where((r) => r['pass'] == true)
                    .map((r) => r['control_us'] as int)
                    .toList()
                  ..sort();
            summary[phase] = {
              'attempts': own.length,
              'passed': times.length,
              'failed': own.length - times.length,
              if (times.isNotEmpty)
                'median_us':
                    (times[(times.length - 1) ~/ 2] +
                        times[times.length ~/ 2]) /
                    2,
              if (times.isNotEmpty)
                'p95_nearest_rank_us':
                    times[math.max(0, (times.length * .95).ceil() - 1)],
            };
          }
          final raw = jsonEncode({
            'scope': 'UPnP SOAP via HTTP loopback. Simulated state, no media or hardware.',
            'actual_playback': null,
            'detection': null,
            'first_frame': null,
            'timing': 'playStream invocation through parsed PLAYING or failure. No verification GET included.',
            'summary': summary,
            'http_requests': box.connections,
            'unexpected_destinations': box.redirected,
            'invalid_requests': box.malformed,
            'rows': rows,
          });
          if (output != null && output.isNotEmpty) {
            File(output).writeAsStringSync('$raw\n', flush: true);
          }
          stdout.writeln('MAX_UPNP_SUMMARY ${jsonEncode(summary)}');
        }

        Future<void> measure(
          UpnpAvTransport transport,
          String phase,
          int i,
        ) async {
          final n = phase == phases.first ? 2 * i : 2 * i + 1;
          final url = box.channel(n);
          final old = box.media;
          final start = box.actions.length;
          Object? error;
          final clock = Stopwatch()..start();
          try {
            await transport.playStream(streamUrl: url, title: title);
          } catch (e) {
            error = e;
          }
          clock.stop();
          final calls = box.actions.sublist(start);
          final valid =
              error == null &&
              box.state == 'PLAYING' &&
              box.media == url &&
              old != url &&
              box.title == title &&
              calls.join(',') == order.join(',');
          rows.add({
            'case': phase,
            'i': i,
            'pass': valid,
            'control_us': clock.elapsedMicroseconds,
            'state': box.state,
            'soap': calls,
            'media_id': n,
            if (error != null) 'error': error.runtimeType.toString(),
          });
        }

        try {
          for (int i = 1; i <= 20; i++) {
            final transport = box.open();
            await measure(transport, phases.first, i);
            await measure(transport, phases.last, i);
            await transport.stop();
          }
          final t = box.open();
          await t.playStream(streamUrl: box.channel(0), title: title);
          await t.pause();
          final paused = await t.currentTransportState();
          await t.resume();
          final resumed = await t.currentTransportState();
          await t.stop();
          final stopped = await t.currentTransportState();
          rows.add({
            'case': 'pause_resume_stop',
            'states': [paused, resumed, stopped],
            'pass':
                paused == 'PAUSED_PLAYBACK' &&
                resumed == 'PLAYING' &&
                stopped == 'STOPPED',
          });

          for (final scenario in faults) {
            box.mode = scenario;
            box.current = true;
            final start = box.actions.length;
            Object? error;
            final clock = Stopwatch()..start();
            try {
              await t.playStream(streamUrl: box.channel(0), title: title);
            } catch (e) {
              error = e;
            }
            clock.stop();
            final calls = box.actions.sublist(start);
            final valid = switch (scenario) {
              'cancel' => error is StateError && !calls.contains('Play'),
              'redirect' =>
                error is Exception &&
                    !calls.contains('Play') &&
                    box.redirected == 0,
              'reject' => error is Exception && !calls.contains('Play'),
              'transition' =>
                error == null &&
                    box.transitionCount == 1 &&
                    box.state == 'PLAYING',
              _ =>
                error is Exception &&
                    calls.contains('Play') &&
                    box.state != 'PLAYING',
            };
            await t.stop(); // l'arrêt reste autorisé après annulation
            rows.add({
              'case': scenario,
              'pass': valid && box.state == 'STOPPED',
              'control_us': clock.elapsedMicroseconds,
              'soap': calls,
              if (error != null)
                'expected_error_type': error.runtimeType.toString(),
            });
          }
        } finally {
          await box.server.close(force: true);
          save();
        }

        expect(box.redirected, 0);
        expect(box.malformed, 0);
        expect(rows.length, 48);
        expect(rows.where((r) => r['pass'] != true), isEmpty);
      }, _LocalOnly());
    },
    timeout: const Timeout(Duration(minutes: 2)),
  );
}
