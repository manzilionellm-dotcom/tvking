"""Exercer le State privé du vrai lecteur dans une copie isolée du projet Flutter."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
FILE = Path("lib/features/player/presentation/video_player_screen.dart")


def replace_once(source, pattern, replacement):
    if source.count(pattern) != 1:
        raise ValueError("Le point d’injection du test a changé : " + pattern)
    return source.replace(pattern, replacement, 1)


def bridge(source, first_picture=False, full_panel=False):
    state = 'QaFirstPictureState' if first_picture else 'QAPlayingAfterCastState'
    # Seules les entrées du moteur, de la session Cast et de la requête réseau sont substituées.
    source = replace_once(source, "    // Mode Bouclier : VPN qui tombe", f"""    if (this is {state}) {{
      (this as {state}).qaInit();
      return;
    }}
    // Mode Bouclier : VPN qui tombe""")
    source = replace_once(source, "    final bool wasOwner = StreamSlot.instance.owns(this);", f"""    if (this is {state}) {{
      (this as {state}).qaDispose();
      super.dispose();
      return;
    }}
    final bool wasOwner = StreamSlot.instance.owns(this);""")
    if first_picture:
        return source + (HERE / "native-first-picture-bridge.dart.fixture").read_text()
    start = source.index("  void _onCastStateChanged() {")
    end = source.index("\n  }", start) + len("\n  }")
    listener = source[start:end].replace("CastManager.instance", "observedManager")
    listener = listener.replace("    if (!_screenActive) return;", """    if (!_screenActive) return;
    final qa = this is QAPlayingAfterCastState ? this as QAPlayingAfterCastState : null;
    final observedManager = qa?.qaManager ?? CastManager.instance;""")
    listener = replace_once(listener, "final CastState st = observedManager.state;",
        "final CastState st = qa != null && qa.qaManager == null ? qa.qaCastState : observedManager.state;")
    source = source[:start] + listener + source[end:]
    if full_panel:
        # Mock side effects outside playback. Keep the panel, selection, debounce,
        # pending Cast transport, Stop listener and original Play binding intact.
        beginning = source.index("  void _applyZap(")
        history = source.index("    RecentlyWatchedRepository.instance.record(next.id);", beginning)
        done = source.index("    // FIX CONNEXIONS",history)
        source = source[:history] + "    if (this is! QAPlayingAfterCastState) {\n" + source[history:done] + "    }\n" + source[done:]
        source = replace_once(source, "if (CastManager.instance.isCasting) {\n        _zapOnCast(next);",
            "if ((this is QAPlayingAfterCastState ? (this as QAPlayingAfterCastState).qaManager! : CastManager.instance).isCasting) {\n        _zapOnCast(next);")
        begin = source.index("  Future<void> _zapOnCast(Channel next)")
        end = source.index("    } on Object catch",begin)
        local = replace_once(source[begin:end], "final CastManager mgr = CastManager.instance;",
            "final CastManager mgr = this is QAPlayingAfterCastState ? (this as QAPlayingAfterCastState).qaManager! : CastManager.instance;")
        local = replace_once(local,"await CastUrlResolver.resolve(next)","this is QAPlayingAfterCastState ? next.streamUrl : await CastUrlResolver.resolve(next)")
        source = source[:begin] + local + source[end:]
        begin = source.index("class _CastingOverlay extends StatelessWidget {")
        panel = source[begin:]
        panel = replace_once(panel,"  const _CastingOverlay({","  final CastManager? qaManager;\n  const _CastingOverlay({\n    this.qaManager,")
        if panel.count("CastManager.instance") != 2:
            raise ValueError("Grand panneau Cast modifié")
        source = source[:begin] + panel.replace("CastManager.instance","(qaManager ?? CastManager.instance)")
    choices = re.findall(r": (_PlayPauseButton\(\s*isPlaying: [^,]+,\s*onTap: _togglePlayPause,\s*\)),", source)
    if len(choices) != 1:
        raise ValueError("Branchement du bouton mobile introuvable ou ambigu")
    addition = (HERE / "cast-phone-play-bridge.dart.fixture").read_text()
    if full_panel:
        addition = replace_once(addition, "  int get stops => engine.stops;",
            "  int get stops => engine.stops;\n" + (HERE / "cast-full-panel-state.dart.fixture").read_text())
        begin = addition.index("  @override Widget build(BuildContext context) => Material(")
        addition = addition[:begin] + """  @override Widget build(BuildContext context) => Material(child: Stack(children: [
    Center(child: IgnorePointer(ignoring: !_overlayVisible, child: QA_ORIGINAL_BUTTON_BINDING)),
    if (_wasCasting) _CastingOverlay(channel: _currentChannel,qaManager:qaManager,
        onZapPrev: _zapPrev,onZapNext: _zapNext)
  ]));
}
"""
    return source + replace_once(addition, "QA_ORIGINAL_BUTTON_BINDING", choices[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phone", type=Path)
    parser.add_argument("--first-picture", action="store_true")
    parser.add_argument("--full-panel", action="store_true")
    args = parser.parse_args()
    phone = args.phone.resolve()
    suite = "native-first-picture" if args.first_picture else ("cast-full-panel" if args.full_panel else "cast-phone-play")
    with tempfile.TemporaryDirectory(prefix=suite + "-") as name:
        dest = Path(name)
        (dest / ".dart_tool").mkdir()
        (dest / "test").mkdir()
        shutil.copytree(phone / "lib", dest / "lib")
        (dest / FILE).write_text(bridge((phone / FILE).read_text(), args.first_picture, args.full_panel))
        for item in ("pubspec.yaml", "pubspec.lock", "l10n.yaml", ".flutter-plugins-dependencies"):
            if (phone / item).is_file():
                shutil.copy2(phone / item, dest / item)
        for item in ("assets", "packages"):
            (dest / item).symlink_to(phone / item, target_is_directory=True)
        for item in ("package_graph.json", "version"):
            if (phone / ".dart_tool" / item).is_file():
                shutil.copy2(phone / ".dart_tool" / item, dest / ".dart_tool" / item)
        config = phone / ".dart_tool/package_config.json"
        packages = json.loads(config.read_text())
        for dep in packages["packages"]:
            if dep["name"] == "tv_king":
                dep["rootUri"] = "../"
            else:
                dep["rootUri"] = urljoin(config.as_uri(), dep["rootUri"])
        (dest / ".dart_tool/package_config.json").write_text(json.dumps(packages))
        test = Path("test") / ("native_first_picture_test.dart" if args.first_picture else "cast_idle_play_test.dart")
        shutil.copy2(HERE / (suite + "-test.dart.fixture"), dest / test)
        if args.full_panel:
            transport = (HERE / "cast-phone-play-test.dart.fixture").read_text().split("void main()", 1)[0]
            (dest/test).write_text("import 'package:tv_king/l10n/generated/app_localizations.dart';\n" + transport + (dest/test).read_text())
        subprocess.run(["flutter", "test", "--no-pub", "--reporter", "expanded",
                        "--dart-define=PLAY_BUILD=true", str(test)], cwd=dest, check=True)


if __name__ == "__main__":
    main()
