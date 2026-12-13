import 'package:flutter/services.dart';
import 'package:flutter/material.dart';
import '../../cast/data/cast_platform.dart';

/// Unités du canevas TV et unités de la fenêtre tactile ne se mélangent pas.
/// Cette frontière s'applique aux écrans migrés, sans toucher à la surface vidéo.
abstract final class MaxMetrics {
  static const double touch = 48;
  static const double icon = 20;
  static const double radius = 14;
  static const double tablet = 600;
  static const Duration searchDelay = Duration(milliseconds: 125);
  static const double safePart = .05;
  static EdgeInsets tvSafety(MediaQueryData mq) => EdgeInsets.fromLTRB(
    (mq.size.width * safePart).clamp(mq.padding.left, double.infinity).toDouble(),
    (mq.size.height * safePart).clamp(mq.padding.top, double.infinity).toDouble(),
    (mq.size.width * safePart).clamp(mq.padding.right, double.infinity).toDouble(),
    (mq.size.height * safePart).clamp(mq.padding.bottom, double.infinity).toDouble(),
  );
  static double margin(Size size) => size.shortestSide >= tablet ? 20 : 12;
  static double heading(double width) => width < 360 ? 21 : width < tablet ? 24 : 30;
}

class MaxViewport extends StatelessWidget {
  const MaxViewport({required this.child, this.sheet = false, super.key});
  final Widget child;
  final bool sheet;
  @override
  Widget build(BuildContext context) {
    final canvas = MediaQuery.of(context);
    final actual = MediaQueryData.fromView(View.of(context));
    if (actual.size.isEmpty || canvas.size.isEmpty) return child;
    if (!CastPlatform.isAndroidHandset) {
      return MediaQuery(data:canvas.copyWith(textScaler: canvas.textScaler == TextScaler.noScaling ? actual.textScaler : canvas.textScaler),child:child);
    }
    // Une feuille modale peut être moins large que la fenêtre. La transformation
    // uniforme inverse celle du parent, y compris sur tablette en mode partagé.
    return LayoutBuilder(builder: (context, box) {
      final ratio = actual.size.width / canvas.size.width;
      final width = (box.hasBoundedWidth ? box.maxWidth : canvas.size.width) * ratio;
      final height = (box.hasBoundedHeight ? box.maxHeight : canvas.size.height) * ratio;
      if (width <= 0 || height <= 0) return const SizedBox.shrink();
      final content = MediaQuery(data:actual.copyWith(size: Size(width,height)),
        child:sheet ? child : SafeArea(child:child));
      if (!sheet) {
        return FittedBox(fit: BoxFit.contain,
          child:SizedBox(width:width,height:height,child:content));
      }
      return SizedBox(width:box.maxWidth, child:FittedBox(fit:BoxFit.contain,alignment:Alignment.bottomCenter,
        child:ConstrainedBox(constraints:BoxConstraints.tightFor(width:width)
          .copyWith(maxHeight:height),child:content)));
    });
  }
}

/// Seules les pages migrées peuvent tourner. Les écrans hérités et le plein
/// écran vidéo conservent leur mise en page paysage. Les boîtes modales
/// (dont le sélecteur de diffusion) n'interrompent pas la rotation.
class MaxRouteOrientation extends NavigatorObserver {
  static final instance = MaxRouteOrientation();
  static const adaptive = RouteSettings(name:'/max/adaptive');
  bool? _wasAdaptive;
  @override
  void didChangeTop(Route<dynamic> topRoute, Route<dynamic>? previousTopRoute) {
    super.didChangeTop(topRoute, previousTopRoute);
    if (!CastPlatform.isAndroidHandset || topRoute is! PageRoute) return;
    final allow = topRoute.isFirst || topRoute.settings.name == adaptive.name;
    if (_wasAdaptive == allow) return;
    _wasAdaptive = allow;
    SystemChrome.setPreferredOrientations([
      if (allow) DeviceOrientation.portraitUp,
      DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight,
    ]);
  }
}
