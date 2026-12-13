import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:tv_king/features/channels/domain/channel.dart';
import 'package:tv_king/features/voice/domain/voice_catalog.dart';

void main() {
  test('MAX • index et requêtes sur 20 000 chaînes synthétiques', () {
    final channels = List.generate(20000, (i) => Channel(
      id:'c$i', name:'Télévision régionale $i', category:'Groupe ${i % 37}',
      isLive:true, streamUrl:'https://example.invalid/$i'));
    final hay = <String,String>{};
    final adult = <String>{};
    final timer = Stopwatch()..start();
    for (final c in channels) {
      prepareChannelSearch(c, hay, adult);
    }
    final indexUs = timer.elapsedMicroseconds;
    final rows = <Map<String,Object>>[];
    const queries = ['19999','television','regionale 17777','introuvable','groupe 36'];
    for (int i=0;i<25;i++) {
      final query = queries[i%queries.length];
      timer.reset();
      final hits = searchCatalog(query:query,channels:channels,movies:const [],
        series:const [],channelHay:hay,adultIds:adult,liveTitle:(c)=>c.name);
      final us = timer.elapsedMicroseconds;
      final ok = query=='introuvable' ? hits.isEmpty : hits.isNotEmpty;
      rows.add({'trial':i+1,'query':query,'us':us,'hits':hits.length,'ok':ok});
    }
    final result = {'engine':'Flutter test, Linux','entries':channels.length,
      'index_us':indexUs,'results':rows,'max_rss_linux_bytes':ProcessInfo.maxRss};
    final path = Platform.environment['MAX_OUTPUT'];
    if (path!=null) File('$path/recherche.json').writeAsStringSync(jsonEncode(result));
    expect(rows.every((r)=>r['ok']==true),isTrue);
  }, timeout: const Timeout(Duration(minutes:3)));
}
