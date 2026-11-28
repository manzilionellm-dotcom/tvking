#!/usr/bin/env bash
# La recette Play et les APK de test exécutent les mêmes régressions sur le correctif assemblé.
set -euo pipefail
flutter test --no-pub --reporter expanded --dart-define=PLAY_BUILD=true \
  test/free_play \
  test/core/app/boot_without_optional_plugins_test.dart \
  test/core/observability/early_diagnostics_test.dart \
  test/features/cast/no_receiver_playback_test.dart \
  test/core/playback/stream_slot_test.dart \
  test/features/channels/channel_metadata_isolate_test.dart \
  test/features/device/device_identity_adopt_test.dart \
  test/features/playlists/panel_getphp_reconcile_test.dart \
  test/features/playlists/panel_source_decision_test.dart \
  test/features/playlists/m3u_rendition_favorite_test.dart \
  test/features/playlists/m3u_catalogue_refresh_test.dart \
  test/features/playlists/m3u_fetcher_failure_test.dart \
  test/features/playlists/m3u_parser_test.dart \
  test/features/playlists/m3u_stream_parity_test.dart \
  test/features/epg/m3u_archive_template_test.dart \
  test/features/epg/xtream_archive_zone_test.dart \
  test/features/epg/xtream_archive_persistence_test.dart \
  test/features/playlists/xtream_atomic_refresh_test.dart \
  test/features/playlists/multiple_active_sources_test.dart \
  test/features/playlists/playlist_database_migration_test.dart \
  test/features/playlists/source_calibrator_test.dart \
  test/features/playlists/xtream_account_info_test.dart \
  test/features/playlists/xtream_client_test.dart \
  test/features/playlists/xtream_url_format_store_test.dart \
  test/features/player/hls_playback_test.dart \
  test/features/player/local_stream_relay_wave2_test.dart \
  test/features/player/one_connection_zapping_test.dart \
  test/features/recordings/data/gallery_access_test.dart \
  test/features/recordings/data/recording_codec_test.dart \
  test/features/recordings/data/recording_safety_test.dart \
  test/features/player/remembered_cast_route_test.dart \
  test/features/player/live_channel_threshold_test.dart \
  test/features/player/live_channel_navigation_test.dart \
  test/features/player/live_channel_swipe_test.dart \
  test/features/player/phone_surface_handoff_test.dart \
  test/features/player/phone_video_test.dart \
  test/features/player/playback_transition_integration_test.dart \
  test/features/player/playback_transition_test.dart \
  test/features/player/upstream_placeholder_test.dart

# The screen under test uses its real event listener and build tree. The test
# bootstrap is isolated to this subshell and its changes must not reach the APK.
(
  fixture_dir=$(cd "$(dirname "$0")" && pwd)
  player=lib/features/player/presentation/video_player_screen.dart
  test_path=test/features/player/rendered_frame_mask_test.dart
  test ! -e "$test_path"
  backup=$(mktemp)
  cp "$player" "$backup"
  original_sum=$(sha256sum "$player")
  restore_frame_source() {
    cp "$backup" "$player"
    rm -f "$backup" "$test_path"
  }
  trap restore_frame_source EXIT
  cp "$fixture_dir/rendered_frame_mask_test.dart" "$test_path"
  python3 "$fixture_dir/prepare-frame-observer-test.py" "$player"
  flutter test --no-pub --reporter expanded --dart-define=PLAY_BUILD=true --dart-define=STANDALONE_FRAME_OBSERVER=true "$test_path"
  restore_frame_source
  trap - EXIT
  test "$(sha256sum "$player")" = "$original_sum"
)
