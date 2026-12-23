// =========================================================
//  gallery_exporter.dart — Export d'enregistrements vers Galerie
// =========================================================
//  Wrapper Dart au-dessus du MethodChannel
//  `com.manzilionellm.tvking/gallery` (impl Kotlin dans
//  gallery/GalleryExporter.kt pour ZUNO).
//
//  Le `RecordingRepository` actuel sauvegarde les .ts dans
//  `/storage/emulated/0/Android/data/<package>/files/Recordings`
//  (storage privé app), qui :
//    - Est INVISIBLE dans la Galerie photo du téléphone
//    - Est PERDU à la désinstallation de l'app
//
//  Cette classe copie l'enregistrement vers `Movies/` via MediaStore —
//  accessible à toutes les apps (Galerie, YouTube, WhatsApp upload, etc.)
//  et survit à la désinstallation.
//
//  Sous ZUNO, le MP4 H.264/AAC validé paraît dans Movies/ZUNO.
// =========================================================

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

class GalleryExporter {
  GalleryExporter._();

  static const MethodChannel _channel =
      MethodChannel('com.manzilionellm.tvking/gallery');

  /// Annule uniquement la copie identifiée. Une publication déjà achevée
  /// ne doit pas être présentée comme une annulation réussie.
  static Future<bool> cancelPublication(String key) async {
    try {
      return await _channel.invokeMethod<bool>('cancelPublication',
          {'recordingKey': key}).timeout(const Duration(seconds: 15)) == true;
    } catch (_) {
      return false;
    }
  }

  /// Résultat de l'export. Contient un flag de succès et, en cas
  /// d'échec, le code + message d'erreur côté natif pour qu'on puisse
  /// l'afficher dans le snackbar (au lieu d'un "indisponible" vague).
  static Future<GalleryExportResult> exportVideo({
    required String srcPath,
    required String displayName,
    String? recordingKey,
    int? recordedAtMillis,
    int? expectedBytes,
    bool retryCancelled = false,
  }) async {
    try {
      final bool? result = await _channel.invokeMethod<bool>(
        // Le canal historique mobile conserve sa commande d’export manuel.
        // La commande LAB reconnaît la même capture après un redémarrage.
        recordingKey == null ? 'exportVideo' : 'publishRecording',
        <String, dynamic>{
          if (recordingKey != null) 'recordingKey': recordingKey,
          if (retryCancelled) 'retryCancelled': true,
          if (recordedAtMillis != null) 'recordedAtMillis': recordedAtMillis,
          if (expectedBytes != null) 'expectedBytes': expectedBytes,
          'srcPath': srcPath,
          'displayName': displayName,
        },
      );
      return GalleryExportResult(success: result ?? false);
    } on PlatformException catch (e) {
      if (kDebugMode) {
        debugPrint('[Gallery] export ${e.code}: ${e.message}');
      }
      return GalleryExportResult(
        success: false,
        errorCode: e.code,
        errorMessage: e.message,
      );
    } on MissingPluginException {
      // Channel pas câblé (ex. iOS, ou build sans overlay)
      if (kDebugMode) debugPrint('[Gallery] channel manquant');
      return const GalleryExportResult(
        success: false,
        errorCode: 'NO_CHANNEL',
        errorMessage: 'Bridge natif manquant',
      );
    }
  }
}

class GalleryExportResult {
  const GalleryExportResult({
    required this.success,
    this.errorCode,
    this.errorMessage,
  });

  final bool success;
  final String? errorCode;
  final String? errorMessage;

  /// Texte court pour le snackbar quand on échoue.
  String get userFacingError {
    if (success) return '';
    final String code = errorCode ?? 'UNKNOWN';
    final String msg = errorMessage ?? '';
    return msg.isEmpty ? code : '$code · $msg';
  }
}
