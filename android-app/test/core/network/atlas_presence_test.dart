import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:tv_king/core/blackbox/black_box_upload_flag.dart';
import 'package:tv_king/core/network/atlas_presence.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  const channel = MethodChannel('com.manzilionellm.tvking/device');
  final bridge = TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  late AtlasPresence presence;
  late int now;
  late int reads;
  Map<String, Object>? sample;

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await blackBoxUploadFlag.set(true);
    reads = now = 0;
    sample = {'vpnActive': false, 'networkType': 'wifi'};
    bridge.setMockMethodCallHandler(channel, (call) async {
      expect(call.method, 'getAtlasNetwork');
      reads++;
      if (sample == null) throw PlatformException(code: 'not_ready');
      return sample;
    });
    presence = AtlasPresence(clock: () => now);
    await presence.start();
    presence.didChangeAppLifecycleState(AppLifecycleState.resumed);
  });

  tearDown(() {
    presence.dispose();
    bridge.setMockMethodCallHandler(channel, null);
  });

  test('compte seulement le premier plan et restaure le même cumul', () async {
    now = 3200;
    final first = await presence.snapshot();
    expect(first['usageSeconds'], 3);
    expect(first['usageEpoch'], matches(RegExp(r'^[0-9a-f]{32}$')));
    now += 650;
    presence.didChangeAppLifecycleState(AppLifecycleState.inactive);
    now += 120000;
    expect(await presence.snapshot(), isEmpty);
    presence.didChangeAppLifecycleState(AppLifecycleState.resumed);
    now += 200;
    expect((await presence.snapshot())['usageSeconds'], 4);
    presence.dispose();
    now += 100000;
    presence = AtlasPresence(clock: () => now);
    await presence.start();
    presence.didChangeAppLifecycleState(AppLifecycleState.resumed);
    final after = await presence.snapshot();
    expect(after['usageSeconds'], 4);
    expect(after['usageEpoch'], first['usageEpoch']);
  });

  test('distingue VPN absent, actif et inconnu, ignore les clés libres', () async {
    expect((await presence.snapshot())['vpnActive'], false);
    sample = {'networkType': 'vpn', 'vpnActive': true, 'private': 'test'};
    final active = await presence.snapshot();
    expect(active['vpnActive'], true);
    expect(active['networkType'], 'vpn');
    expect(active.containsKey('private'), false);
    sample = {'networkType': 'bad', 'vpnActive': 'false'};
    final malformed = await presence.snapshot();
    expect(malformed.containsKey('vpnActive'), false);
    expect(malformed.containsKey('networkType'), false);
    sample = null;
    final absent = await presence.snapshot();
    expect(absent.containsKey('vpnActive'), false);
    expect(absent.containsKey('networkType'), false);
    expect(absent['usageSeconds'], 0);
  });

  test('oublie le délai au changement de route, après une pause ou à 2 min', () async {
    final wifi = await presence.snapshot();
    expect(wifi.containsKey('atlasRttMs'), false);
    presence.recordRoundTrip(wifi, 83);
    expect((await presence.snapshot())['atlasRttMs'], 83);
    sample = {'vpnActive': true, 'networkType': 'wifi'};
    final vpn = await presence.snapshot();
    expect(vpn.containsKey('atlasRttMs'), false);
    presence.recordRoundTrip(vpn, 50);
    presence.didChangeAppLifecycleState(AppLifecycleState.paused);
    presence.didChangeAppLifecycleState(AppLifecycleState.resumed);
    expect((await presence.snapshot()).containsKey('atlasRttMs'), false);
    presence.recordRoundTrip(vpn, 50);
    now += 120001;
    expect((await presence.snapshot()).containsKey('atlasRttMs'), false);
    expect((await presence.snapshot(atlasRttMs: 65))['atlasRttMs'], 65);
    for (final ms in [-1, 0, 10001]) {
      expect((await presence.snapshot(atlasRttMs: ms)).containsKey('atlasRttMs'), false);
    }
  });

  test('désactivation immédiate, sans lecture native ni rattrapage', () async {
    now = 5000;
    await blackBoxUploadFlag.set(false);
    now += 42000;
    expect(await presence.snapshot(atlasRttMs: 5), isEmpty);
    expect(reads, 0);
    await blackBoxUploadFlag.set(true);
    expect((await presence.snapshot())['usageSeconds'], 5);
    now += 2000;
    expect((await presence.snapshot())['usageSeconds'], 7);
  });
}
