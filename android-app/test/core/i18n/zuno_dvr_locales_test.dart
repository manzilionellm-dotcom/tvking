import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/l10n/generated/app_localizations.dart';

/// Les accesseurs générés peuvent reprendre la langue de référence lorsqu'il
/// manque une clé. Lire les catalogues vérifie que chacun livre ses propres
/// libellés, y compris les erreurs que les tests d'écran ne rencontrent pas.
Map<String, dynamic> _catalogue(String code) =>
    jsonDecode(File('lib/l10n/app_$code.arb').readAsStringSync())
        as Map<String, dynamic>;

void main() {
  final champs = _catalogue('fr').keys.where((cle) =>
      cle.startsWith('dvr') ||
      cle.startsWith('zunoPaid') ||
      const {
        'recordingSourceProtected',
        'recordingNoMedia',
        'recordingStartUnavailable',
        'recordingGallerySaving',
        'recordingGallerySaved',
      }.contains(cle));

  for (final locale in AppLocalizations.supportedLocales) {
    final code = locale.languageCode;
    test('DVR et activation payante en $code', () async {
      final catalogue = _catalogue(code);
      for (final cle in champs) {
        final texte = catalogue[cle] as String?;
        expect(texte?.trim() ?? '', isNotEmpty, reason: '$code / $cle');
        expect(texte!.toLowerCase(), isNot(contains('novatube')),
            reason: '$code / $cle');
      }

      // Vérifier aussi les messages réellement chargés dans l'application.
      final mots = await AppLocalizations.delegate.load(locale);
      expect(mots.dvrLabel, catalogue['dvrLabel']);
      expect(mots.dvrSchedule, catalogue['dvrSchedule']);
      expect(mots.dvrMobileAlarm, catalogue['dvrMobileAlarm']);
      expect(mots.dvrMobileGalleryFailed, catalogue['dvrMobileGalleryFailed']);
      expect(mots.recordingGallerySaved, catalogue['recordingGallerySaved']);
      expect(mots.zunoPaidActivate, catalogue['zunoPaidActivate']);
      expect(mots.zunoPaidSupport, catalogue['zunoPaidSupport']);
    });
  }
}
