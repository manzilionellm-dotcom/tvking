"""Exercer le State privé du vrai lecteur dans une copie isolée du projet Flutter."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urljoin

HERE = Path(__file__).resolve().parent
FILE = Path("lib/features/player/presentation/video_player_screen.dart")


def replace_once(source, pattern, replacement):
    if source.count(pattern) != 1:
        raise ValueError("Le point d’injection du test a changé : " + pattern)
    return source.replace(pattern, replacement, 1)


def bridge(source):
    # Seules les entrées du moteur, de la session Cast et de la requête réseau sont substituées.
    source = replace_once(source, "    // Mode Bouclier : VPN qui tombe", """    if (this is QAPlayingAfterCastState) {
      (this as QAPlayingAfterCastState).qaInit();
      return;
    }
    // Mode Bouclier : VPN qui tombe""")
    source = replace_once(source, "    final bool wasOwner = StreamSlot.instance.owns(this);", """    if (this is QAPlayingAfterCastState) {
      (this as QAPlayingAfterCastState).qaDispose();
      super.dispose();
      return;
    }
    final bool wasOwner = StreamSlot.instance.owns(this);""")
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
    phone = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="cast-phone-play-") as name:
        dest = Path(name)
        (dest / ".dart_tool").mkdir()
        (dest / "test").mkdir()
        shutil.copytree(phone / "lib", dest / "lib")
        (dest / FILE).write_text(bridge((phone / FILE).read_text()))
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
        test = Path("test/cast_idle_play_test.dart")
        shutil.copy2(HERE / "cast-phone-play-test.dart.fixture", dest / test)
        subprocess.run(["flutter", "test", "--no-pub", "--reporter", "expanded",
                        "--dart-define=PLAY_BUILD=true", str(test)], cwd=dest, check=True)


if __name__ == "__main__":
    main()
