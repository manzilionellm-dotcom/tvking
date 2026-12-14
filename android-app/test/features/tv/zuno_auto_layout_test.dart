import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/core/app/app_platform.dart';
import 'package:tv_king/features/tv/presentation/zuno_handset_navigation.dart';

void main() {
  const edition = String.fromEnvironment('ZUNO_EDITION');
  const phone = edition == 'auto' || edition == 'handset';
  const android = TargetPlatform.android;

  setUp(() {
    final oldTv = AppPlatform.isTv;
    final oldZuno = AppPlatform.isZuno;
    AppPlatform.isTv = false;
    AppPlatform.isZuno = false;
    addTearDown(() {
      AppPlatform.isTv = oldTv;
      AppPlatform.isZuno = oldZuno;
    });
  });

  testWidgets(
    'le mobile conserve la navigation tactile et le canal du produit ZUNO',
    (_) async {
      AppPlatform.configureZuno(isAndroidHandset: true);
      expect(usesZunoHandsetLayout, phone);
      expect(AppPlatform.id, 'tv');
      expect(AppPlatform.deviceKind, 'mobile');
      expect(zunoHandsetOrientations, contains(DeviceOrientation.portraitUp));
    },
    variant: TargetPlatformVariant.only(android),
  );

  testWidgets(
    'avant détection et sur une box, auto garde le paysage sans offre mobile',
    (_) async {
      expect(usesZunoHandsetLayout, edition == 'handset');
      AppPlatform.configureZuno(isAndroidHandset: false);
      expect(usesZunoHandsetLayout, edition == 'handset');
      expect(AppPlatform.deviceKind, 'tv');
      expect(zunoLegacyOrientations, isNot(contains(DeviceOrientation.portraitUp)));
    },
    variant: TargetPlatformVariant.only(android),
  );

  testWidgets(
    'Windows ne passe pas au parcours commercial Android',
    (_) async {
      AppPlatform.configureZuno(isAndroidHandset: true);
      expect(usesZunoHandsetLayout, isFalse);
    },
    variant: TargetPlatformVariant.only(TargetPlatform.windows),
  );
}
