import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

import '../../../core/theme/app_colors.dart';
import '../../../core/theme/app_text_styles.dart';
import '../../subscription/data/subscription_backend.dart';

/// Une configuration commune, sans identifiant appareil ni adresse de flux.
class HomeCinema extends StatefulWidget {
  const HomeCinema({super.key, required this.builder});
  final Widget Function(BuildContext, Widget? cinema) builder;

  @override
  State<HomeCinema> createState() => _HomeCinemaState();
}

class _HomeCinemaState extends State<HomeCinema> with WidgetsBindingObserver {
  static const _cacheKey = 'atlas.home_cinema.v1';
  final _client = http.Client();
  List<_Slide> _slides = const [];
  int _index = 0;
  int _seconds = 8;
  Timer? _timer;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_load());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _syncTimer();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      _syncTimer();
      unawaited(_load(refreshOnly: true));
    } else {
      _timer?.cancel();
      _timer = null;
    }
  }

  Future<void> _load({bool refreshOnly = false}) async {
    try {
      final prefs = await SharedPreferences.getInstance();
      if (!mounted) return;
      final cached = prefs.getString(_cacheKey);
      if (!refreshOnly && cached != null) {
        try {
          _apply(jsonDecode(cached));
        } catch (_) {
          // Un cache illisible ne bloque jamais la lecture serveur.
        }
      }
      final response = await _client
          .get(Uri.parse('$kSubscriptionBaseUrl/api/home-cinema'))
          .timeout(const Duration(seconds: 5));
      if (!mounted ||
          response.statusCode != 200 ||
          response.bodyBytes.length > 20000) {
        return;
      }
      if (_apply(jsonDecode(response.body))) {
        await prefs.setString(_cacheKey, response.body);
      }
    } catch (_) {
      // Hors ligne, conserver le dernier réglage, ou l'accueil habituel.
    }
  }

  bool _apply(Object? raw) {
    if (!mounted ||
        raw is! Map<String, dynamic> ||
        raw['enabled'] is! bool ||
        raw['slides'] is! List ||
        raw['seconds'] is! int) {
      return false;
    }
    final seconds = raw['seconds'] as int;
    final rows = raw['slides'] as List;
    if (seconds < 4 || seconds > 30 || rows.length > 10) return false;
    final slides = <_Slide>[];
    if (raw['enabled'] == true) {
      for (final row in rows) {
        final slide = _Slide.parse(row);
        if (slide == null) return false;
        slides.add(slide);
      }
      if (slides.isEmpty) return false;
    }
    setState(() {
      _slides = slides;
      _seconds = seconds;
      _index = 0;
    });
    _syncTimer();
    return true;
  }

  void _syncTimer() {
    _timer?.cancel();
    _timer = null;
    if (!mounted ||
        _slides.length < 2 ||
        MediaQuery.disableAnimationsOf(context) ||
        ModalRoute.isCurrentOf(context) == false ||
        WidgetsBinding.instance.lifecycleState != AppLifecycleState.resumed) {
      return;
    }
    _timer = Timer.periodic(Duration(seconds: _seconds), (_) {
      if (mounted) setState(() => _index = (_index + 1) % _slides.length);
    });
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _timer?.cancel();
    _client.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final slide = _slides.isEmpty ? null : _slides[_index];
    final metadata = slide == null
        ? null
        : Padding(
            padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
            child: Align(
              alignment: AlignmentDirectional.centerEnd,
              child: FractionallySizedBox(
                widthFactor: 0.6,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    Text(
                      slide.title,
                      textAlign: TextAlign.end,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: AppTextStyles.headlineLarge,
                    ),
                    if (slide.details.isNotEmpty)
                      Text(
                        slide.details,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: AppTextStyles.bodyMedium,
                      ),
                    if (slide.rating != null)
                      Text(
                        '★ ${slide.rating}/10',
                        style: AppTextStyles.bodyLarge,
                      ),
                  ],
                ),
              ),
            ),
          );
    // Toujours garder le contenu au même emplacement dans l'arbre lorsque
    // le carrousel est actif : un changement de visuel ne prend pas le focus.
    return Stack(
      fit: StackFit.expand,
      children: [
        if (slide != null)
          Positioned.fill(
            child: IgnorePointer(
              child: RepaintBoundary(
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    Image.network(
                      slide.image,
                      key: ValueKey(slide.image),
                      fit: BoxFit.cover,
                      cacheWidth: 1280,
                      excludeFromSemantics: true,
                      errorBuilder: (context, error, stack) =>
                          const SizedBox.shrink(),
                    ),
                    DecoratedBox(
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                          stops: const [0, 0.28, 1],
                          colors: [
                            AppColors.voidSurface.withValues(alpha: 0.64),
                            AppColors.voidSurface.withValues(alpha: 0.76),
                            AppColors.voidSurface.withValues(alpha: 0.98),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        KeyedSubtree(
          key: const ValueKey('tv-home-content'),
          child: widget.builder(context, metadata),
        ),
      ],
    );
  }
}

class _Slide {
  const _Slide(this.image, this.title, this.details, this.rating);
  final String image;
  final String title;
  final String details;
  final num? rating;

  static _Slide? parse(Object? raw) {
    if (raw is! Map<String, dynamic>) return null;
    final image = raw['image'];
    final title = raw['title'];
    final details = raw['details'];
    final rating = raw['rating'];
    if (image is! String ||
        title is! String ||
        details is! String ||
        title.isEmpty ||
        title.length > 120 ||
        details.length > 160 ||
        (rating != null &&
            (rating is! num ||
                !rating.isFinite ||
                rating < 0 ||
                rating > 10))) {
      return null;
    }
    final uri = Uri.tryParse(image);
    if (uri == null ||
        uri.scheme != 'https' ||
        uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment) {
      return null;
    }
    return _Slide(image, title, details, rating as num?);
  }
}
