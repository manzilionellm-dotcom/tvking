import 'dart:convert';
import 'dart:io';
import 'package:flutter/widgets.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';
import 'package:tv_king/core/app/device_memory.dart';
import 'package:tv_king/core/app/panel_live_wait.dart';
import 'package:tv_king/core/flavor/flavor.dart';
import 'package:tv_king/features/device/data/device_identity.dart';
import 'package:tv_king/features/playlists/data/playlist_database.dart';
import 'package:tv_king/features/playlists/data/playlist_repository.dart';
class FixtureTransport extends http.BaseClient {
  final io = IOClient();
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    final uri = request.url.replace(scheme:'http',host:'127.0.0.1',port:18880);
    final local = http.Request(request.method,uri);
    local.headers.addAll(request.headers);
    local.bodyBytes = await request.finalize().toBytes();
    return io.send(local);
  }
  @override
  void close() => io.close();
}
void check(bool ok,String label) { if (!ok) throw StateError(label); }
void main() async {
  WidgetsFlutterBinding.ensureInitialized();
  try {
    FlavorConfig.setCurrent(FlavorConfig.sevenMotion);
    await DeviceMemory.ensureLoaded();
    final db=await PlaylistDatabase.instance.database;
    final repo=PlaylistRepository.instance;
    final panel=PanelLiveWait.instance;
    final code=await DeviceIdentity.instance.mac;
    const panelUrl='http://127.0.0.1:18880';
    panel.clientFactory=FixtureTransport.new;
    await http.runWithClient(() async {
      final response=await http.get(Uri.parse('$panelUrl/test/profile'));
      final count=(jsonDecode(response.body) as Map)['count'] as int;
      final event={'mac':code,'seq':1,'type':'source','order_id':'ord_00000042'};
      var refusal=false;
      try { await panel.acceptSocketFrame(event); } catch(_) {refusal=true;}
      check(refusal && await panel.cursorFor(code)==0,'unexpected cursor after 503');
      final own=await repo.addM3uPlaylist(name:'Personnel',url:'$panelUrl/test/own.m3u');
      check(own.channelCount==1,'personal import while panel down');
      await http.post(Uri.parse('$panelUrl/test/allow'));
      final timer=Stopwatch()..start();
      int? first;
      final watcher=repo.channelsStream.listen((items){
        if (items.any((c)=>c.name.startsWith('SEVEN-42-'))) first??=timer.elapsedMilliseconds;
      });
      await panel.acceptSocketFrame(event);
      final ack=timer.elapsedMilliseconds;
      final saved=await panel.cursorFor(code);
      final rows=await db.rawQuery('SELECT count(*) AS n FROM channels');
      await watcher.cancel();
      await http.post(Uri.parse('$panelUrl/test/complete'),body:jsonEncode({'size':count,'android_rows':rows.single['n'],'cursor':saved,'after_ack_ms':ack,'channels_published_ms':first,'reported_ram_mb':DeviceMemory.totalMb,'cap':DeviceMemory.channelCap}));
      check(rows.single['n']==count+1 && saved==1,'incomplete durable catalogue');
    },FixtureTransport.new);
    print('SEVEN_ANDROID_ATLAS_COMPLETED');
  } catch (e) {
    print('SEVEN_ANDROID_ATLAS_FAILED ${e.runtimeType}');
  }
}
