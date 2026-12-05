import 'dart:io';

import 'package:path/path.dart' as p;
import 'package:path_provider/path_provider.dart';
import 'package:sqflite/sqflite.dart';

/// Dossier des données internes de ZUNO.
///
/// Android : inchangé (documents privés de l'app).
/// Windows : dossier de l'application (%APPDATA%\Zuno\Zuno), jamais
/// « Documents » : OneDrive, l'accès contrôlé aux dossiers ou une stratégie
/// d'entreprise peuvent l'interdire, et un paquet MSIX y virtualise
/// correctement AppData, pas Documents.
Future<Directory> zunoDataDirectory() async => Platform.isWindows
    ? getApplicationSupportDirectory()
    : getApplicationDocumentsDirectory();

/// Prend un instantané SQLite cohérent, y compris les transactions validées
/// dans le WAL. Une copie incomplète ne peut jamais devenir la base active.
Future<void> migrateWindowsDocumentsFile(String fileName, Directory target,
    {Future<Directory> Function()? legacyDir}) async {
  if (!Platform.isWindows && legacyDir == null) return;
  final destination = File(p.join(target.path, fileName));
  if (await destination.exists()) return;
  late final File legacy;
  try {
    final docs = await (legacyDir ?? getApplicationDocumentsDirectory)();
    legacy = File(p.join(docs.path, fileName));
    if (!await legacy.exists()) return;
  } catch (_) {
    // Un dossier Documents inaccessible ne bloque pas une nouvelle installation.
    return;
  }
  await target.create(recursive: true);
  final lock = await File('${destination.path}.migration.lock')
      .open(mode: FileMode.append);
  try {
    await lock.lock(FileLock.blockingExclusive);
    if (await destination.exists()) return;
    final temporary = File('${destination.path}.part');
    if (await temporary.exists()) await temporary.delete();
    try {
      final source = await openReadOnlyDatabase(legacy.path, singleInstance: false);
      try {
        await source.rawQuery('VACUUM INTO ?', <Object?>[temporary.path]);
      } finally {
        await source.close();
      }
      await temporary.rename(destination.path);
    } finally {
      if (await temporary.exists()) await temporary.delete();
    }
  } finally {
    await lock.close();
  }
}
