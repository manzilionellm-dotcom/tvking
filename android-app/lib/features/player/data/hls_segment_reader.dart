// Flux HLS avec segments MPEG-TS multiplexés pour le relais lecture + REC.
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import '../../recordings/data/nova_dvr_runtime.dart';

enum _VariantAudio { videoOnly, unspecified, multiplexed, external, audioOnly }

/// Les refus d'accès explicites ne sont pas des coupures de transport.
/// Un segment 404 peut en revanche être encore en publication sur le CDN.
bool isDvrAccessDenied(int status) =>
    const {401, 403, 407, 429, 451}.contains(status);

class HlsSegmentReader {
  HlsSegmentReader({this.dvrActive});

  final bool Function()? dvrActive;
  int? _nextSequence;
  Timer? _timer;
  Completer<void>? _waiting;
  bool _closed = false;
  final _withoutProgress = Stopwatch();

  void close() {
    _closed = true;
    _timer?.cancel();
    _waiting?.complete();
    _waiting = null;
  }

  Future<void> _wait(Duration duration) {
    if (_closed || duration <= Duration.zero) return Future.value();
    final waiting = _waiting = Completer<void>();
    _timer = Timer(duration, () {
      _waiting = null;
      waiting.complete();
    });
    return waiting.future;
  }

  static Uri _resolve(Uri base, String value) {
    final uri = base.resolve(value);
    if (!{'http', 'https'}.contains(uri.scheme) || uri.host.isEmpty) {
      throw const FormatException('Adresse HLS non HTTP');
    }
    return uri;
  }

  // CODECS peut contenir plusieurs valeurs dans une seule chaîne entre guillemets.
  static final _attribute = RegExp(
    r'(?:^|,)\s*([A-Z0-9-]+)\s*=\s*(?:"([^"]*)"|([^,"]+))',
  );

  static Map<String, String> _attributes(String line) => {
        for (final m in _attribute.allMatches(
          line.substring(line.indexOf(':') + 1),
        ))
          m[1]!: (m[2] ?? m[3]!).trim(),
      };

  static const _audioCodecs = {
    'mp4a',
    'aac',
    'ac-3',
    'ec-3',
    'ac-4',
    'alac',
    'flac',
    'opus',
    'mp3',
    'mha1',
    'mhm1',
    'dtsc',
    'dtse',
    'dtsh',
    'dtsl',
    'dtsx',
    'lpcm'
  };
  static const _videoCodecs = {
    'avc1',
    'avc2',
    'avc3',
    'avc4',
    'hvc1',
    'hev1',
    'dvh1',
    'dvhe',
    'dvav',
    'dva1',
    'av01',
    'vp08',
    'vp09',
    'vp8',
    'vp9',
    'mp4v',
    'mp2v'
  };
  static const _textCodecs = {'wvtt', 'stpp', 'tx3g'};

  static _VariantAudio _audioInVariant(
    Map<String, String> attrs,
    Set<String> inBandAudioGroups,
  ) {
    final group = attrs['AUDIO'];
    if (!kNovaDvrLab) {
      return group == null ? _VariantAudio.unspecified : _VariantAudio.external;
    }
    if (group != null && !inBandAudioGroups.contains(group)) {
      return _VariantAudio.external;
    }
    final codecs = (attrs['CODECS'] ?? '')
        .split(',')
        .map((codec) => codec.trim().toLowerCase().split('.').first)
        .toSet();
    final audio = codecs.any(_audioCodecs.contains);
    final video = codecs.any(_videoCodecs.contains);
    final allKnown = codecs.every(
      (c) =>
          _videoCodecs.contains(c) ||
          _audioCodecs.contains(c) ||
          _textCodecs.contains(c),
    );
    if (audio && !video && allKnown && !attrs.containsKey('RESOLUTION')) {
      return _VariantAudio.audioOnly;
    }
    if (group != null || audio && (video || attrs.containsKey('RESOLUTION'))) {
      return _VariantAudio.multiplexed;
    }
    if (video && !audio && allKnown) return _VariantAudio.videoOnly;
    return _VariantAudio.unspecified;
  }

  /// Le relais transmet un seul flux de segments TS au lecteur et au fichier.
  /// Un groupe AUDIO sans URI a une piste intégrée au flux de la variante ;
  /// un groupe avec uniquement des URI demanderait une deuxième connexion et un remux.
  static Uri _captureVariant(List<String> lines, Uri master) {
    final inBandAudioGroups = <String>{};
    if (kNovaDvrLab) {
      for (final line in lines.where((s) => s.startsWith('#EXT-X-MEDIA:'))) {
        final attrs = _attributes(line);
        final group = attrs['GROUP-ID'];
        if (attrs['TYPE'] == 'AUDIO' &&
            group != null &&
            !attrs.containsKey('URI')) {
          inBandAudioGroups.add(group);
        }
      }
    }
    var hasSeparateAudio = false;
    final variants = <({Uri uri, int bandwidth, _VariantAudio audio})>[];
    Map<String, String>? pending;
    for (final line in lines) {
      if (line.startsWith('#EXT-X-STREAM-INF:')) {
        pending = _attributes(line);
      } else if (pending != null && line.isNotEmpty && !line.startsWith('#')) {
        final audio = _audioInVariant(pending, inBandAudioGroups);
        final bandwidth = int.tryParse(pending['BANDWIDTH'] ?? '');
        pending = null;
        if (audio == _VariantAudio.external ||
            audio == _VariantAudio.audioOnly) {
          hasSeparateAudio = true;
          continue;
        }
        if (bandwidth != null) {
          variants.add((
            uri: _resolve(master, line),
            bandwidth: bandwidth,
            audio: audio,
          ));
        }
      }
    }
    if (kNovaDvrLab && hasSeparateAudio) {
      variants.removeWhere(
        (variant) => variant.audio == _VariantAudio.videoOnly,
      );
    }
    if (variants.isEmpty) {
      throw const FormatException('Variante multiplexée introuvable');
    }
    variants.sort((a, b) {
      final priority = a.audio.index.compareTo(b.audio.index);
      return priority != 0 ? priority : a.bandwidth.compareTo(b.bandwidth);
    });
    return variants.last.uri;
  }

  /// Adresse finale après les redirections HTTP, y compris relatives.
  /// Elle identifie le format et sert de base aux références du manifeste.
  static Uri effectiveUri(Uri base, HttpClientResponse response) =>
      response.redirects
          .fold(base, (uri, redirect) => uri.resolveUri(redirect.location));

  static Future<Uint8List> _bytes(HttpClientResponse response, int limit,
      {bool manifest = false, Stream<List<int>>? source}) async {
    if (response.contentLength > limit) {
      throw const FormatException('Ressource HLS trop grande');
    }
    final data = BytesBuilder(copy: false);
    // Le client conserve les octets TS. Pour les manifestes compressés, la
    // limite porte aussi sur le texte décompressé avant sa lecture en UTF-8.
    final gzipManifest = manifest &&
        response.headers
                .value(HttpHeaders.contentEncodingHeader)
                ?.toLowerCase() ==
            'gzip';
    final input = source ?? response;
    final body = gzipManifest ? gzip.decoder.bind(input) : input;
    await for (final chunk in body.timeout(const Duration(seconds: 15))) {
      if (data.length + chunk.length > limit) {
        throw const FormatException('Ressource HLS trop grande');
      }
      data.add(chunk);
    }
    return data.takeBytes();
  }

  Future<HttpClientResponse> _fetch(HttpClient client, Uri uri,
      {String? range}) async {
    final request =
        await client.getUrl(uri).timeout(const Duration(seconds: 15));
    if (range != null) request.headers.set(HttpHeaders.rangeHeader, range);
    final response = await request.close().timeout(const Duration(seconds: 15));
    if (response.statusCode != (range == null ? 200 : 206)) {
      if (dvrActive?.call() == true && isDvrAccessDenied(response.statusCode)) {
        throw const FormatException('Accès HLS refusé');
      }
      throw HttpException('HTTP ${response.statusCode} en capture HLS');
    }
    return response;
  }

  Stream<Uint8List> read(
      HttpClient client, Uri uri, HttpClientResponse response,
      {Stream<List<int>>? initialBody}) async* {
    var depth = 0;
    _withoutProgress
      ..reset()
      ..start();
    while (!_closed) {
      uri = effectiveUri(uri, response);
      final body = utf8.decode(await _bytes(response, 1024 * 1024,
          manifest: true, source: initialBody));
      initialBody = null;
      final lines = const LineSplitter()
          .convert(body)
          .map((line) => line.trim())
          .toList();
      if (lines.isEmpty || lines.first != '#EXTM3U') {
        throw const FormatException('Manifeste HLS absent');
      }
      // Refuser aussi une clé annoncée au niveau du catalogue, avant
      // la première requête vers une variante ou un segment.
      if (dvrActive?.call() == true &&
          lines.any((line) =>
              line.startsWith('#EXT-X-SESSION-KEY:') ||
              line.startsWith('#EXT-X-KEY:') &&
                  _attributes(line)['METHOD'] != 'NONE')) {
        throw const FormatException('Capture HLS protégée');
      }
      if (lines.any((line) => line.startsWith('#EXT-X-STREAM-INF:'))) {
        if (++depth > 3) throw const FormatException('Master HLS imbriquée');
        uri = _captureVariant(lines, uri);
        response = await _fetch(client, uri);
        continue;
      }

      var sequence = 0;
      var targetSeconds = 4;
      Duration? duration;
      ({int length, int? offset})? range;
      Uri? previousUri;
      int? previousEnd;
      final segments = <({
        int sequence,
        Uri uri,
        Duration duration,
        int? offset,
        int? length
      })>[];
      for (final line in lines) {
        if (line.startsWith('#EXT-X-MEDIA-SEQUENCE:')) {
          sequence = int.parse(line.split(':').last);
          if (sequence < 0) {
            throw const FormatException('Séquence HLS invalide');
          }
        } else if (line.startsWith('#EXT-X-TARGETDURATION:')) {
          targetSeconds = int.parse(line.split(':').last);
        } else if (line.startsWith('#EXT-X-KEY:') &&
                !RegExp(r'(?:[:,])METHOD=NONE(?:,|$)').hasMatch(line) ||
            line.startsWith('#EXT-X-MAP:') ||
            line.startsWith('#EXT-X-GAP')) {
          throw const FormatException(
              'Capture TS incompatible avec cette playlist');
        } else if (line.startsWith('#EXT-X-BYTERANGE:')) {
          final m =
              RegExp(r'^#EXT-X-BYTERANGE:(\d+)(?:@(\d+))?$').firstMatch(line);
          if (m == null) throw const FormatException('Plage HLS invalide');
          range = (length: int.parse(m[1]!), offset: int.tryParse(m[2] ?? ''));
        } else if (line.startsWith('#EXTINF:')) {
          final seconds = double.parse(line.substring(8).split(',').first);
          if (!seconds.isFinite || seconds <= 0) {
            throw const FormatException('Durée HLS invalide');
          }
          duration = Duration(microseconds: (seconds * 1000000).round());
        } else if (line.isNotEmpty && !line.startsWith('#')) {
          if (duration == null) {
            throw const FormatException('Durée du segment absente');
          }
          final source = _resolve(uri, line);
          final offset = range == null
              ? null
              : range.offset ?? (source == previousUri ? previousEnd : null);
          if (range != null && (offset == null || range.length <= 0)) {
            throw const FormatException('Plage HLS ambiguë');
          }
          segments.add((
            sequence: sequence++,
            uri: source,
            duration: duration,
            offset: offset,
            length: range?.length
          ));
          previousEnd = offset == null ? null : offset + range!.length;
          previousUri = source;
          duration = null;
          range = null;
        }
      }
      final ended = lines.contains('#EXT-X-ENDLIST');
      if (segments.isNotEmpty) {
        _nextSequence ??= ended
            ? segments.first.sequence
            : segments[math.max(0, segments.length - 3)].sequence;
        if (_nextSequence! < segments.first.sequence) {
          throw const FormatException('Segment sorti de la fenêtre HLS');
        }
      }
      var delivered = false;
      for (final s in segments) {
        if (_closed) return;
        if (s.sequence < _nextSequence!) continue;
        final range = s.offset == null
            ? null
            : 'bytes=${s.offset}-${s.offset! + s.length! - 1}';
        final clock = Stopwatch()..start();
        final media = await _fetch(client, s.uri, range: range);
        if (range != null) {
          final expected = 'bytes ${s.offset}-${s.offset! + s.length! - 1}/';
          if (!(media.headers
                  .value(HttpHeaders.contentRangeHeader)
                  ?.startsWith(expected) ??
              false)) {
            throw const FormatException('Plage HLS différente de la demande');
          }
        }
        final ts = await _bytes(media, 24 * 1024 * 1024);
        if (s.length != null && ts.length != s.length) {
          throw const HttpException('Segment HLS incomplet');
        }
        if (ts.length < 188 ||
            ts.length % 188 != 0 ||
            ts[0] != 0x47 ||
            (ts.length > 188 && ts[188] != 0x47)) {
          throw const FormatException(
              'Le segment reçu ne contient pas de paquets MPEG-TS');
        }
        if (_closed) return;
        delivered = true;
        _nextSequence = s.sequence + 1;
        _withoutProgress.reset();
        yield ts;
        await _wait(s.duration - clock.elapsed);
      }
      if (_closed || ended) return;
      if (_withoutProgress.elapsed.inSeconds >=
          math.max(30, targetSeconds * 3)) {
        throw const HttpException('La playlist HLS ne progresse plus');
      }
      if (!delivered) {
        await _wait(
            Duration(milliseconds: (targetSeconds * 500).clamp(250, 3000)));
      }
      if (_closed) return;
      response = await _fetch(client, uri);
    }
  }
}
