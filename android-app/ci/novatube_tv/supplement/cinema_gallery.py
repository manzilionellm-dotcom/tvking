"""Galerie MAX hors réseau, uniquement dans le dossier test/ du checkout CI.

Lancez depuis android-app après préparation du build. Les deux copies Dart
ne diffèrent de leur source que par les imports relatifs et la préparation
de données locales dans initState. Aucun changement dans lib/.
"""
from pathlib import Path
import hashlib
import json
import os
import posixpath
import re
import shutil

here = Path(__file__).resolve().parent
src = Path('lib/features/tv/presentation')
dest = Path('test/novatube_tv')
dest.mkdir(parents=True, exist_ok=True)
output = Path(os.environ['MAX_OUTPUT'])
output.mkdir(parents=True, exist_ok=True)
files = ['tv_cinema_detail_screen.dart', 'tv_cinema_screen.dart']
history = {}


def bind(text, cls, body):
    marker = '  void initState() {'
    begin = text.index(marker, text.index('class ' + cls + ' extends')) + len(marker)
    end = text.index('\n  }\n', begin)
    assert 'super.initState();' in text[begin:end]
    return text[:begin] + '\n    super.initState();\n' + body + text[end:]


def redirect(match):
    path = match[1]
    if path in files:
        return "import 'gallery_" + path + "';"
    absolute = posixpath.normpath("features/tv/presentation/" + path)
    return "import 'package:tv_king/" + absolute + "';"


for filename in files:
    original = (src/filename).read_text()
    text = re.sub(r"^import '([^':]+)';", redirect, original, flags=re.MULTILINE)
    if filename == files[0]:
        text = bind(text, '_TvMovieDetailScreenState', """
    _d = CinemaDetails(
      plot: widget.title.plot,
      genre: 'Texte synthétique',
      director: 'Équipe de test',
      cast: 'Aucun interprète réel',
    );""")
        text = bind(text, '_TvSeriesScreenState', """
    _s = SeriesDetails(
      details: CinemaDetails(plot: widget.title.plot),
      seasons: [
        for (int n = 1; n <= 3; n++)
          CinemaSeason(number: n, name: 'Saison $n', episodeCount: 6),
      ],
      episodes: {
        for (int n = 1; n <= 3; n++)
          n: [
            for (int e = 1; e <= 6; e++)
              CinemaEpisode(
                id: 'lab-$n-$e', remoteId: 'lab-$n-$e',
                seriesId: widget.title.id, season: n, number: e,
                title: e == 2 ? 'Texte de contrôle pour vérifier les titres longs' : 'Séquence de laboratoire $e',
                streamUrl: '', containerExt: '',
                plot: 'Sans source vidéo ni illustration.',
              ),
          ],
      },
    );
    _loading = false;
    _season = 1;""")
    else:
        text = bind(text, '_TvCinemaScreenState', """
    _loadingCats = false;
    _cats = [
      for (int n = 1; n <= 8; n++)
        CinemaCategory(key: 'lab-$n', name: 'Groupe de test $n', parts: const []),
    ];
    _sel = _Sel(_View.category, _cats.first);
    _titles = [
      for (int n = 1; n <= 24; n++)
        CinemaTitle(
          id: 'lab-m-$n', kind: widget.kind, sourceKey: 'lab', remoteId: 'lab-$n',
          categoryKey: _cats.first.key, searchKey: 'lab $n',
          name: n == 1 ? 'Laboratoire · Sans affiche' : 'Essai ${n.toString().padLeft(2, "0")}',
          plot: 'Mire de catalogue sans contenu réel.',
        ),
    ];
    _focused.value = _titles.first;""")
    assert text.count('Widget build(') == original.count('Widget build(')
    history[filename] = {
        'source_sha256': hashlib.sha256(original.encode()).hexdigest(),
        'fixture_sha256': hashlib.sha256(text.encode()).hexdigest(),
        'adaptive': 'MaxViewport(' in text,
    }
    (dest/('gallery_' + filename)).write_text(text)

shutil.copyfile(here/'max_gallery_test.dart.in', dest/'max_gallery_test.dart')
(output/'cinema-fixtures.json').write_text(json.dumps(history, indent=2))
