import 'dart:async';
import 'dart:ui' show FlutterView;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

import 'tv_scaled_viewport.dart';

/// Le constructeur officiel active cette disposition pour l'APK téléphone.
/// Les éditions adaptative, TV et Windows conservent leur canevas.
bool get usesZunoHandsetLayout =>
    const String.fromEnvironment('ZUNO_EDITION') == 'handset' &&
    !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

const List<DeviceOrientation> zunoHandsetOrientations = <DeviceOrientation>[
  DeviceOrientation.portraitUp,
  DeviceOrientation.landscapeLeft,
  DeviceOrientation.landscapeRight,
];

const List<DeviceOrientation> zunoLegacyOrientations = <DeviceOrientation>[
  DeviceOrientation.landscapeLeft,
  DeviceOrientation.landscapeRight,
];

/// L'accueil du téléphone accepte le portrait. Le catalogue et le lecteur
/// utilisent leur disposition large. Un dialogue garde l'orientation de la
/// page qui l'a ouvert. On regroupe les changements sur une même frame.
class ZunoHandsetNavigation extends NavigatorObserver with WidgetsBindingObserver {
  final ValueNotifier<bool> legacyPage = ValueNotifier<bool>(false);
  bool _pendingLegacy = false;
  bool _scheduled = false;
  bool _disposed = false;
  FlutterView? _view;
  bool _homeWasPortrait = false;
  Timer? _restoreTimeout;

  bool get _viewIsPortrait {
    final Size? size = _view?.physicalSize;
    return size != null && size.height > size.width;
  }

  @override
  void didChangeTop(Route<dynamic> topRoute, Route<dynamic>? previousTopRoute) {
    if (topRoute is! PageRoute<dynamic>) return;
    final enteringLegacy = !topRoute.isFirst;
    if (enteringLegacy && !_pendingLegacy) {
      // Mémorise la fenêtre réellement présentée avant de forcer le paysage.
      // Une seconde ouverture pendant la restauration garde l'origine initiale.
      if (_restoreTimeout == null) {
        final state = navigator;
        _view = state == null ? null : View.of(state.context);
        _homeWasPortrait = _viewIsPortrait;
      }
      _stopRestoring();
    }
    _pendingLegacy = enteringLegacy;
    if (_scheduled || legacyPage.value == _pendingLegacy) return;
    _scheduled = true;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _scheduled = false;
      if (_disposed || legacyPage.value == _pendingLegacy) return;
      legacyPage.value = _pendingLegacy;
      if (_pendingLegacy) {
        unawaited(SystemChrome.setPreferredOrientations(zunoLegacyOrientations));
      } else if (_homeWasPortrait && !_viewIsPortrait) {
        // SCREEN_ORIENTATION_USER peut conserver la dernière rotation forcée.
        // Android doit d'abord rendre le portrait, puis reprendre les choix
        // de l'utilisateur. Une tablette peut refuser cette demande en fenêtre.
        WidgetsBinding.instance.addObserver(this);
        _restoreTimeout = Timer(const Duration(seconds: 3), _finishRestoring);
        unawaited(SystemChrome.setPreferredOrientations(
          const <DeviceOrientation>[DeviceOrientation.portraitUp],
        ));
      } else {
        unawaited(SystemChrome.setPreferredOrientations(zunoHandsetOrientations));
      }
    });
  }

  @override
  void didChangeMetrics() {
    if (_restoreTimeout != null && _viewIsPortrait) {
      _finishRestoring();
    }
  }

  void _stopRestoring() {
    if (_restoreTimeout == null) return;
    _restoreTimeout!.cancel();
    _restoreTimeout = null;
    WidgetsBinding.instance.removeObserver(this);
  }

  void _finishRestoring() {
    _stopRestoring();
    if (!_pendingLegacy && !_disposed) {
      unawaited(SystemChrome.setPreferredOrientations(zunoHandsetOrientations));
    }
  }

  void dispose() {
    _disposed = true;
    _stopRestoring();
    legacyPage.dispose();
  }
}

/// En multi-fenêtre ou sur un grand écran, Android peut garder le portrait.
/// Le lecteur et les anciens écrans utilisent alors une zone 16:9 au-dessus
/// du clavier, à l'intérieur de la fenêtre accordée par le système.
class ZunoHandsetViewport extends StatelessWidget {
  const ZunoHandsetViewport({required this.legacyPage, required this.child, super.key});

  final bool legacyPage;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final screen = MediaQuery.of(context);
    final portrait = screen.orientation == Orientation.portrait;
    if (!legacyPage || !portrait) {
      return TvScaledViewport(usePhysicalSize: !legacyPage && portrait, child: child);
    }
    return SafeArea(
      child: Padding(
        padding: EdgeInsets.only(bottom: screen.viewInsets.bottom),
        child: Center(
          child: AspectRatio(
            aspectRatio: 16 / 9,
            child: LayoutBuilder(
              builder: (context, area) => MediaQuery(
                data: screen.copyWith(
                  size: area.biggest,
                  padding: EdgeInsets.zero,
                  viewPadding: EdgeInsets.zero,
                  viewInsets: EdgeInsets.zero,
                  systemGestureInsets: EdgeInsets.zero,
                ),
                child: TvScaledViewport(child: child),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
