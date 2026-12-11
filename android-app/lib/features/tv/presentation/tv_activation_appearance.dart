import 'dart:convert';

import 'package:http/http.dart' as http;

import '../../subscription/data/subscription_backend.dart';

class TvActivationAppearance {
  const TvActivationAppearance({
    this.title = '',
    this.subtitle = '',
    this.amber = false,
  });

  final String title;
  final String subtitle;
  final bool amber;

  static TvActivationAppearance parse(Object? body) {
    if (body is! Map || body['enabled'] != true) {
      return const TvActivationAppearance();
    }
    String clean(Object? input, int max) {
      if (input is! String || input.length > max) return '';
      return input.trim();
    }

    return TvActivationAppearance(
      title: clean(body['title'], 40),
      subtitle: clean(body['subtitle'], 100),
      amber: body['look'] == 'amber',
    );
  }

  static Future<TvActivationAppearance> load() async {
    try {
      final response = await http
          .get(Uri.parse('$kSubscriptionBaseUrl/api/activation-appearance'))
          .timeout(const Duration(seconds: 4));
      if (response.statusCode == 200) return parse(jsonDecode(response.body));
    } catch (_) {
      // No setting and network failures preserve the existing screen.
    }
    return const TvActivationAppearance();
  }
}
