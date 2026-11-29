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


def bridge(source, first_picture=False):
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
    choices = re.findall(r": (_PlayPauseButton\(\s*isPlaying: [^,]+,\s*onTap: _togglePlayPause,\s*\)),", source)
    if len(choices) != 1:
        raise ValueError("Branchement du bouton mobile introuvable ou ambigu")
    addition = (HERE / "cast-phone-play-bridge.dart.fixture").read_text()
    return source + replace_once(addition, "QA_ORIGINAL_BUTTON_BINDING", choices[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phone", type=Path)
    parser.add_argument("--first-picture", action="store_true")
    args = parser.parse_args()
    phone = args.phone.resolve()
    suite = "native-first-picture" if args.first_picture else "cast-phone-play"
    with tempfile.TemporaryDirectory(prefix=suite + "-") as name:
        dest = Path(name)
        (dest / ".dart_tool").mkdir()
        (dest / "test").mkdir()
        shutil.copytree(phone / "lib", dest / "lib")
        (dest / FILE).write_text(bridge((phone / FILE).read_text(), args.first_picture))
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
        subprocess.run(["flutter", "test", "--no-pub", "--reporter", "expanded",
                        "--dart-define=PLAY_BUILD=true", str(test)], cwd=dest, check=True)


if __name__ == "__main__":
    main()
