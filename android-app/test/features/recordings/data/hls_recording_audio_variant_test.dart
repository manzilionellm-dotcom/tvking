import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/recordings/data/nova_dvr_runtime.dart';
import 'package:tv_king/features/player/data/hls_segment_reader.dart';

// Le serveur renvoie un segment TS marqué par variante. Le test vérifie
// les URL que le relais a effectivement demandées avant d'écrire le segment.
Future<List<String>> record(String master, {bool unsupported = false}) async {
  final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
  final client = HttpClient();
  final requests = <String>[];
  server.listen((request) async {
    final path = request.uri.path;
    requests.add(path);
    if (path == '/master.m3u8') {
      request.response.write('#EXTM3U\n$master');
    } else if (path.endsWith('.m3u8')) {
      request.response.write('#EXTM3U\n#EXT-X-TARGETDURATION:1\n'
          '#EXTINF:0.01,\npart.ts\n#EXT-X-ENDLIST\n');
    } else {
      request.response.add([0x47, ...List.filled(187, 0)]);
    }
    await request.response.close();
  });
  try {
    final url = Uri.parse('http://127.0.0.1:${server.port}/master.m3u8');
    final response = await (await client.getUrl(url)).close();
    final recording = HlsSegmentReader().read(client, url, response).toList();
    if (unsupported) {
      await expectLater(recording, throwsA(isA<FormatException>()));
    } else {
      final segments = await recording;
      expect(segments.single.length, 188);
    }
    return requests;
  } finally {
    client.close(force: true);
    await server.close(force: true);
  }
}

void main() {
  const mixed =
      '#EXT-X-STREAM-INF:BANDWIDTH=200,CODECS="avc1.42c01e,mp4a.40.2"\n'
      'standard/index.m3u8\n'
      '#EXT-X-STREAM-INF:CODECS="avc1.640028,mp4a.40.2",BANDWIDTH=400\n'
      'hd/index.m3u8\n'
      '#EXT-X-STREAM-INF:BANDWIDTH=900,CODECS="avc1.640033"\n'
      'silent/index.m3u8\n'
      '#EXT-X-STREAM-INF:BANDWIDTH=950,CODECS="mp4a.40.2"\n'
      'audio/index.m3u8\n';
  test('REC choisit la meilleure variante contenant image et son', () async {
    expect(
        await record(mixed), ['/master.m3u8', '/hd/index.m3u8', '/hd/part.ts']);
  }, skip: !kNovaDvrLab);
  test('REC accepte la rendition audio intégrée sans URI dans son groupe',
      () async {
    final urls = await record(
        '#EXT-X-STREAM-INF:BANDWIDTH=400,AUDIO="audio-main"\n'
        'with-audio/index.m3u8\n'
        '#EXT-X-STREAM-INF:BANDWIDTH=900,CODECS="avc1"\nsilent/index.m3u8\n'
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio-main",NAME="Français, principal"\n'
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio-main",NAME="Autre",URI="other.m3u8"\n');
    expect(urls,
        ['/master.m3u8', '/with-audio/index.m3u8', '/with-audio/part.ts']);
  }, skip: !kNovaDvrLab);
  test('REC refuse la copie silencieuse quand tout le son est externe',
      () async {
    final urls = await record(
        '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="lang",URI="audio.m3u8"\n'
        '#EXT-X-STREAM-INF:BANDWIDTH=100,AUDIO="lang",CODECS="avc1,mp4a.40.2"\n'
        'external/index.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=200,CODECS="avc1"\nsilent/index.m3u8\n',
        unsupported: true);
    expect(urls, ['/master.m3u8']);
  }, skip: !kNovaDvrLab);
  test('REC conserve la vidéo seule lorsque le direct ne déclare aucun son',
      () async {
    final urls =
        await record('#EXT-X-STREAM-INF:BANDWIDTH=50,CODECS="avc1.42c01e"\n'
            'silent/index.m3u8\n');
    expect(urls.last, '/silent/part.ts');
  });
  test('un catalogue sans CODECS conserve la meilleure variante historique',
      () async {
    final urls = await record('#EXT-X-STREAM-INF:BANDWIDTH=100\na/index.m3u8\n'
        '#EXT-X-STREAM-INF:BANDWIDTH=500\nb/index.m3u8\n');
    expect(urls.last, '/b/part.ts');
  });
  test('les autres éditions gardent leur sélection historique', () async {
    expect((await record(mixed)).last, '/audio/part.ts');
  }, skip: kNovaDvrLab);
}
