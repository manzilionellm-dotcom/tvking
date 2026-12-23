import 'dart:async';
import 'dart:io';

import '../../../core/blackbox/black_box_redaction.dart';
import '../../../core/curation/title_curator.dart';
import '../../channels/domain/channel.dart';
import '../../player/data/local_stream_relay.dart';
import '../domain/recording.dart';
import 'recording_repository.dart';
import 'nova_dvr_storage.dart';

/// Une instance par créneau. Seule la tâche de capture manipule le relais,
/// même si le programmateur annule pendant l'ouverture du fichier.
class NovaDvrCapture {
  final _ready = Completer<bool>();
  final _finished = Completer<bool>();
  final _cancel = Completer<void>();
  bool _started = false;
  String? _path;

  Future<bool> get done => _finished.future;
  String? get filePath => _path;

  Future<bool> start(Channel channel, String title) {
    if (_started || _cancel.isCompleted) return Future.value(false);
    _started = true;
    unawaited(_capture(channel, title));
    return _ready.future;
  }

  Future<void> stop() async {
    if (!_cancel.isCompleted) _cancel.complete();
    if (!_started && !_finished.isCompleted) _finished.complete(false);
    await done;
  }

  Future<void> _capture(Channel channel, String title) async {
    final relay = LocalStreamRelay.instance;
    final repo = RecordingRepository.instance;
    final url = channel.streamUrl.trim();
    File? file;
    Future<RelayRecordingResult>? closing;
    Timer? diskWatch;
    String reason = 'diskError';
    bool interrupted = false;
    void diskStop(String cause) {
      interrupted = true;
      reason = cause;
      if (!_cancel.isCompleted) _cancel.complete();
    }

    Recording? recording;
    bool success = false;
    int? expectedBytes;
    try {
      final uri = Uri.tryParse(url);
      if (!channel.isLive ||
          uri == null ||
          !const {'http', 'https'}.contains(uri.scheme) ||
          uri.host.isEmpty ||
          relay.isRecording(url)) {
        return;
      }
      // Certains fournisseurs emploient l'adresse du flux comme identifiant.
      // Ne jamais la copier dans SQLite, le nom de fichier ou les diagnostics.
      if ([
        channel.id,
        channel.name,
        title,
      ].any((v) => redactBlackBox(v) != v || v.contains('://'))) {
        return;
      }

      final dir = await repo.getRecordingsDir();
      if (_cancel.isCompleted) return;
      final stamp = DateTime.now().microsecondsSinceEpoch;
      final output =
          await File('${dir.path}/DVR-$stamp.ts').create(exclusive: true);
      file = output;
      final path = output.path;
      if (_cancel.isCompleted ||
          !await relay.startRecording(
              realUrl: url, filePath: path, dvr: true) ||
          !relay.isRecordingFile(path)) {
        return;
      }
      // startRecording peut aussi retourner true pour le REC d'un autre écran.
      // Attacher les deux observateurs à notre fichier avant tout nouvel await.
      final closed = relay.recordingResult(url);
      closing = closed;
      final ready = relay.firstRecordedData(url);
      diskWatch = NovaDvrStorage.instance.monitor(
          path, () async => diskStop('lowSpace'),
          onMissing: () async => diskStop('diskMissing'));
      final hasMedia = await Future.any<bool>([
        ready.then<bool>(
          (received) => received && !_cancel.isCompleted
              ? _hasTransportStream(output, relay, closed)
              : false,
        ),
        _cancel.future.then((_) => false),
      ]).timeout(const Duration(seconds: 20), onTimeout: () => false);
      if (!hasMedia || _cancel.isCompleted) return;
      if (!relay.isRecordingFile(path) &&
          await closed != RelayRecordingResult.completed) {
        return;
      }
      recording = await repo.startRecording(
        channelId: channel.id,
        channelName: TitleCurator.curate(channel.name),
        programTitle: title,
        filePath: path,
      );
      if (_cancel.isCompleted) return;
      _path = path;
      _ready.complete(true);

      // Un HLS fini peut s'être fermé pendant la création de la fiche.
      final end = await Future.any<RelayRecordingResult?>([
        closed,
        _cancel.future.then((_) => null),
      ]);
      if (end == null && relay.isRecordingFile(path)) {
        expectedBytes = await relay.stopRecording(url);
      }
      final result = await closed;
      if (result == RelayRecordingResult.completed) {
        expectedBytes = await file.length();
      } else if (result != RelayRecordingResult.stopped) {
        reason = result == RelayRecordingResult.unsupported
            ? 'unsupported'
            : 'serverUnreachable';
        return;
      }
      success = !interrupted &&
          expectedBytes != null &&
          expectedBytes > 0 &&
          await file.length() == expectedBytes;
    } catch (_) {
      // Les exceptions réseau peuvent contenir l'URL et ses identifiants.
      success = false;
    } finally {
      diskWatch?.cancel();
      try {
        if (file != null && relay.isRecordingFile(file.path)) {
          await relay.stopRecording(url);
        }
        if (recording != null && _path != null) {
          final complete = await repo.finishRecording(
            recording,
            expectedBytes: expectedBytes,
            publish: success,
            stopReason: success ? null : reason,
          );
          success = success && complete;
        } else if (recording != null) {
          await repo.delete(recording);
        } else {
          // Le relais peut avoir détaché le fichier avant que le système
          // ne ferme le descripteur. Windows interdit alors sa suppression.
          if (closing != null) await closing.timeout(const Duration(seconds: 3));
          await file?.delete();
        }
      } catch (_) {
        success = false;
      }
      if (!_ready.isCompleted) _ready.complete(false);
      _finished.complete(success);
    }
  }

  // Un serveur HTTP peut renvoyer une page d'erreur avec un statut 200.
  // Le signal du relais précède parfois l'écriture effective par IOSink.
  Future<bool> _hasTransportStream(
    File file,
    LocalStreamRelay relay,
    Future<RelayRecordingResult> closed,
  ) async {
    const packet = 188;
    while (!_cancel.isCompleted && await file.length() < packet) {
      if (!relay.isRecordingFile(file.path)) {
        await closed;
        break;
      }
      await Future<void>.delayed(const Duration(milliseconds: 40));
    }
    if (_cancel.isCompleted) return false;
    final reader = await file.open();
    try {
      final bytes = await reader.read(packet * 8);
      if (bytes.length < packet) return false;
      for (int i = 0; i + packet <= bytes.length; i += packet) {
        if (bytes[i] != 0x47 || bytes[i + 3] & 0xc0 != 0) return false;
      }
      return true;
    } finally {
      await reader.close();
    }
  }
}
