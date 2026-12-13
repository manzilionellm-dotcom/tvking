"""Essais de disposition hors APK, sur le checkout CI éphémère uniquement."""
import json, os
from pathlib import Path
assert os.environ['ZUNO_APP_ID'] == 'com.sevenmotion.novatube.tv' and os.environ['CI'] == 'true'
ui = Path('lib/features/tv/presentation')
dest = Path('test/novatube_tv')
ratios = [int(os.environ[k]) for k in ('GROUPES','CHAINES','VIDEO')]
columns = int(os.environ['GRID'])
assert sum(ratios) == 100 and 4 <= columns <= 6

def edit(p, pairs):
    s = p.read_text()
    for before, after in pairs:
        assert s.count(before) == 1, before
        s = s.replace(before, after)
    p.write_text(s)

edit(ui/'tv_live_screen.dart', [(f'Expanded(flex: {n}, child: {c})',
    f'Expanded(flex: {t}, child: {c})') for n,c,t in zip((22,28,50),('cList','list','preview'),ratios)])
edit(ui/'tv_cinema_common.dart',[('clamp(1, limit).toInt();',f'clamp(1, {columns}).toInt();')])
out=Path(os.environ['MAX_OUTPUT'])
(out/'hypothese.json').write_text(json.dumps({'mode':os.environ['MODE'],'groups_channels_preview':ratios,'columns':columns}))
home=(dest/'max_home_test.dart').read_text()
fonts=home.split('  setUpAll(() async {')[1].split('  });')[0]
p=dest/'max_live_layout_test.dart'
s=p.read_text()
s=s[:s.index('  // Mesures de rendu')]+s[s.index("  testWidgets('Direct MAX • revenir"):]
s=s.replace("import 'ahem_fonts.dart';","""import 'dart:typed_data';
import 'dart:ui' as ui;
import 'package:flutter/rendering.dart';""")
s=s.replace('installAhemFonts();', fonts).replace('removeAhemFonts();','')
s=s.replace('const Size(1184, 672)','const Size(1152, 648)').replace('    try {\n      await tester.pumpWidget(MaterialApp(','''    final key=GlobalKey();
    try {
      await tester.pumpWidget(MaterialApp(''')
s=s.replace('home: Scaffold(body: TvLiveScreen()),','home: RepaintBoundary(key:key,child:const Scaffold(body: TvLiveScreen())),')
s=s.replace('      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);','''      await tester.pump(const Duration(milliseconds:500));
      final root=Platform.environment['MAX_OUTPUT']!;
      final box=key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
      List<double> bounds(Finder find) {
        final r=tester.getRect(find);
        return [r.left,r.top,r.width,r.height];
      }
      final rects={'lists':[bounds(find.byType(ListView).first),bounds(find.byType(ListView).last)],
        'preview':bounds(find.byType(TvLivePreview)), 'labels': [for (final t in find.descendant(of:find.byType(ListView).last,matching:find.byType(Text)).evaluate()) if(t.renderObject is RenderBox) (t.renderObject as RenderBox).size.width]};
      await tester.runAsync(() async {
        final image=await box.toImage();
        final bytes=await image.toByteData(format:ui.ImageByteFormat.png);
        File('$root/direct.png').writeAsBytesSync(bytes!.buffer.asUint8List());
        File('$root/direct.json').writeAsStringSync(jsonEncode(rects));
        image.dispose();
      });
      await tester.sendKeyEvent(LogicalKeyboardKey.arrowDown);''')
p.write_text(s)
