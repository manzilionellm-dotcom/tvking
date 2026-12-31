import 'package:native_video_player/native_video_player.dart';

import '../../../l10n/generated/app_localizations.dart';

String? playbackProxyFailureText(AppLocalizations texts, NativeProxyFailure? failure) =>
    switch (failure) {
      NativeProxyFailure.configuration => texts.playbackProxyConfigurationError,
      NativeProxyFailure.authentication => texts.playbackProxyAuthenticationError,
      NativeProxyFailure.connection => texts.playbackProxyConnectionError,
      NativeProxyFailure.stream => texts.playbackProxyStreamError,
      null => null,
    };
