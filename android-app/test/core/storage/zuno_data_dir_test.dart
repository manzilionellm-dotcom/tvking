import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';
import 'package:tv_king/core/storage/zuno_data_dir.dart';

void main() {
  setUpAll(() {
    sqfliteFfiInit();
    databaseFactory = databaseFactoryFfiNoIsolate;
  });

  test('migrates committed WAL, retains source, and never replaces a newer database', () async {
    final root = await Directory.systemTemp.createTemp('zuno-mig');
    addTearDown(() => root.delete(recursive: true));
    final docs = await Directory('${root.path}/Documents').create();
    final app = Directory('${root.path}/AppData/Zuno');
    final legacy = await openDatabase('${docs.path}/tv_king.db', singleInstance: false);
    try {
      await legacy.rawQuery('PRAGMA journal_mode = WAL');
      await legacy.execute('CREATE TABLE entries (id INTEGER PRIMARY KEY)');
      await legacy.insert('entries', <String, Object>{'id': 17});
      await migrateWindowsDocumentsFile('tv_king.db', app, legacyDir: () async => docs);
      final upgraded = await openDatabase('${app.path}/tv_king.db');
      try {
        expect(await upgraded.query('entries'), <Object>[<String, Object>{'id': 17}]);
        await upgraded.delete('entries');
        await migrateWindowsDocumentsFile('tv_king.db', app, legacyDir: () async => docs);
        expect(await upgraded.query('entries'), isEmpty);
      } finally {
        await upgraded.close();
      }
      expect(await legacy.query('entries'), hasLength(1));
    } finally {
      await legacy.close();
    }
  });

  test('unreadable legacy folder never throws', () async {
    final Directory root = Directory.systemTemp.createTempSync('zuno-mig');
    try {
      await migrateWindowsDocumentsFile('tv_king.db', root,
          legacyDir: () async => throw const FileSystemException('denied'));
      expect(File('${root.path}/tv_king.db').existsSync(), isFalse);
    } finally {
      root.deleteSync(recursive: true);
    }
  });
}
