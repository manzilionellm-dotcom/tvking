"""Essai public, borné et non invasif du 4K Player original.

Les XML, images de menus et journaux bruts restent dans RUNNER_TEMP/private.
Le dossier publié ne contient que des valeurs techniques explicitement admises.
Aucun serveur, compte, liste distante ou réglage de lecteur n'est modifié.
"""
import argparse
import hashlib
import io
import json
import math
import re
import statistics
import subprocess
import time
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageChops, ImageStat

PKG = "com.manthefew"
COMPONENT = PKG + "/com.kkstore.fourkplayer.HomeActivity"
EXPECTED = "3252f904c3cad76c28a0ea0099c53eeba7adb933cf155a55edfb952ab6e33165"
GENERIC = {"favorite", "favorites", "recents", "reload", "refresh channels", "reload channels", "live tv", "change server", "settings", "movies", "series", "playlists", "currently online", "all", "all channels", "news", "general", "loading", "loading channels", "please wait", "no channels", "no channels found", "no playlist", "no server", "retry", "refresh", "ok", "cancel", "back", "got it", "allow", "while using the app", "no internet connection", "network error", "server error", "connection failed", "trial expired", "activation required", "play", "full screen", "fullscreen"}
BAD = re.compile(r"adult|porn|xxx|\bsex\b|eroti|18\+")
# Les titres complets des listes ne sortent pas de ce processus. Seul le nom
# public reconnu dans cette liste blanche sert à expliquer le choix de chaîne.
CHANNELS = [("demo", r"\bdemo\b|big buck bunny|sintel|tear[s ]of steel"), ("France 24", r"france\s*24"), ("Euronews", r"euro\s*news"), ("BBC News", r"bbc.*news|bbc.*world"), ("DW", r"\bdw\b|deutsche welle"), ("France 2", r"france\s*2\b"), ("ARTE", r"\barte\b"), ("TF1", r"\btf\s*1\b"), ("BFM TV", r"\bbfm\b"), ("CNN", r"\bcnn\b"), ("Al Jazeera", r"al.?jazeera"), ("Bloomberg", r"bloomberg"), ("TV5 Monde", r"tv5\s*monde"), ("NHK World", r"nhk.*world")]
CATTERNS = [("demo", r"demo|test"), ("news", r"news|information|actualit"), ("general", r"general"), ("France", r"france|french|francais"), ("all", r"^all(?: channels)?$|^tout(?:es)?$")]


def norm(value):
    return " ".join(unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower().split())


def bounds(node):
    values = list(map(int, re.findall(r"\d+", node.get("bounds", ""))))
    return values if len(values) == 4 and values[2] > values[0] and values[3] > values[1] else None


class Probe:
    def __init__(self, apk, out, private):
        self.out, self.private = out, private
        out.mkdir(parents=True, exist_ok=True)
        private.mkdir(parents=True, exist_ok=True)
        self.started = time.monotonic()
        self.counter = 0
        self.playlist_initialized = False
        self.result = {"status": "unmeasured", "scope": "Original APK; normal public UI; existing list only", "sha256": hashlib.sha256(apk.read_bytes()).hexdigest(), "actions": [], "screens": [], "limitations": ["Android 11 emulator, Pixel 2, x86_64, SwiftShader; not a physical TV", "No controlled source reference: no absolute color fidelity or source-quality score", "Display size is not decoded video resolution", "Surface presentation statistics are not source dropped-frame counters"]}
        if self.result["sha256"] != EXPECTED:
            raise RuntimeError("apk_hash_mismatch")
        text = subprocess.check_output(["aapt", "dump", "badging", str(apk)], text=True)
        self.result["apk"] = {}
        for name, pattern in [("package", r"package: name='([^']+)'"), ("version_name", r"versionName='([^']+)'"), ("version_code", r"versionCode='([^']+)'"), ("label", r"application-label:'([^']+)'"), ("launcher", r"launchable-activity: name='([^']+)'")]:
            m = re.search(pattern, text)
            if m:
                self.result["apk"][name] = m[1]
        self.result["device"] = {key: self.adb("shell", "getprop", prop).strip() for key, prop in [("android", "ro.build.version.release"), ("api", "ro.build.version.sdk"), ("abi", "ro.product.cpu.abilist")]}
        package = self.adb("shell", "dumpsys", "package", PKG)
        self.uid = re.search(r"userId=(\d+)", package)
        self.uid = self.uid[1] if self.uid else None
        self.result["installed"] = {"present": "Package [" + PKG + "]" in package, "version_name": (re.search(r"versionName=([^\s]+)", package).group(1) if re.search(r"versionName=([^\s]+)", package) else None)}

    def adb(self, *args, binary=False, timeout=18):
        done = subprocess.run(["adb", "-s", "emulator-5554", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
        if done.returncode:
            raise RuntimeError("adb_command_failed_" + args[0])
        return done.stdout if binary else done.stdout.decode("utf-8", "replace")

    def elapsed(self):
        return round(time.monotonic() - self.started, 2)

    def flush(self):
        (self.out / "result.json").write_text(json.dumps(self.result, ensure_ascii=False, indent=2) + "\n")

    def foreground(self):
        text = self.adb("shell", "dumpsys", "activity", "activities")
        m = re.search(r"mResumedActivity:.*? ([a-zA-Z0-9._]+/[a-zA-Z0-9._]+)", text)
        return m[1] if m and (m[1].startswith(PKG + "/") or m[1].startswith("com.android.")) else "unattributed"

    def image(self):
        return Image.open(io.BytesIO(self.adb("exec-out", "screencap", "-p", binary=True, timeout=35))).convert("RGB")

    def screen(self, stage):
        self.counter += 1
        target = "/sdcard/qa4k-live-ui.xml"
        root = None
        for attempt in range(2):
            try:
                # Une erreur uiautomator ne doit jamais relire le dump précédent.
                self.adb("shell", "rm", "-f", target)
                self.adb("shell", "uiautomator", "dump", target, timeout=20)
                raw = self.adb("exec-out", "cat", target)
                (self.private / (str(self.counter) + ".xml")).write_text(raw)
                root = ET.fromstring(raw)
                break
            except (RuntimeError, subprocess.TimeoutExpired, ET.ParseError):
                time.sleep(1)
        if root is None:
            self.result["screens"].append({"at_s": self.elapsed(), "stage": stage, "xml_available": False, "activity": self.foreground()})
            self.flush()
            return None
        image = self.image()
        image.save(self.private / (str(self.counter) + ".png"))
        known = []
        ids = []
        for n in root.iter("node"):
            label = norm(n.get("text", "") or n.get("content-desc", ""))
            rid = n.get("resource-id", "")
            if label in GENERIC:
                known.append(label)
            if rid.startswith(PKG + ":id/") and bounds(n):
                ids.append({"id": rid.split(":id/")[1], "bounds": bounds(n), "clickable": n.get("clickable") == "true", "has_text": bool(label)})
        self.result["screens"].append({"at_s": self.elapsed(), "stage": stage, "xml_available": True, "activity": self.foreground(), "screen_px": list(image.size), "public_labels": sorted(set(known)), "views": ids[:180]})
        self.flush()
        return root

    def tap(self, node, purpose, matched=None):
        box = bounds(node)
        if not box:
            raise RuntimeError("observed_target_has_no_bounds")
        self.result["actions"].append({"at_s": self.elapsed(), "action": "tap_observed_UI", "purpose": purpose, "resource_id": node.get("resource-id", ""), "matched_public_label": matched, "bounds": box})
        self.flush()
        self.adb("shell", "input", "tap", str((box[0] + box[2]) // 2), str((box[1] + box[3]) // 2))
        time.sleep(2)

    def find(self, root, names=(), ids=()):
        if root is None:
            return None
        return next((n for n in root.iter("node") if bounds(n) and n.get("enabled", "true") == "true" and n.get("package") in (PKG, "com.android.systemui", "com.android.permissioncontroller", "com.google.android.permissioncontroller") and (norm(n.get("text", "") or n.get("content-desc", "")) in names or n.get("resource-id", "").split(":id/")[-1] in ids)), None)

    def blocker(self, root):
        if root is None:
            return None
        texts = [norm(n.get("text", "") or n.get("content-desc", "")) for n in root.iter("node")]
        patterns = [("activation_required", r"activation required|activate (?:your |the )?(?:app|device)|license (?:invalid|required)|licence (?:invalide|requise)"), ("subscription_expired", r"trial.*expired|subscription.*expired|license.*expired|licence.*expir|abonnement.*expir"), ("network_or_server_error", r"no internet connection|network error|server error|connection failed|unable to connect|could not connect"), ("empty_channel_list", r"^no channels(?: found| available)?$|^no playlist(?: found| available)?$|^no servers?(?: found| available)?$")]
        for code, pattern in patterns:
            if any(re.search(pattern, s) for s in texts):
                return code
        for n in root.iter("node"):
            if "EditText" in n.get("class", ""):
                field = norm(" ".join((n.get("text", ""), n.get("content-desc", ""), n.get("resource-id", ""))))
                if n.get("password") == "true" or re.search(r"password|username|activation|\bpin\b|login", field):
                    return "credential_or_pin_required"
        return None

    def clear_system_overlay(self, root):
        if root is None:
            return False
        for n in root.iter("node"):
            if n.get("package") in ("com.android.systemui", "com.android.permissioncontroller", "com.google.android.permissioncontroller"):
                label = norm(n.get("text", ""))
                if label in ("got it", "ok", "allow", "while using the app") and bounds(n):
                    self.tap(n, "dismiss_observed_system_prompt", label)
                    return True
        return False


    def open_home_module(self, root, label, purpose):
        # HOME est un carrousel : le premier tap recentre une tuile latérale.
        # Le second tap utilise impérativement la nouvelle position constatée.
        for attempt in range(2):
            target = self.find(root, names=(label,))
            if target is None:
                return root, "home_module_label_not_observable"
            self.tap(target, purpose, label.upper())
            time.sleep(3)
            root = self.screen(purpose + "_after_tap_" + str(attempt + 1))
            stop = self.blocker(root)
            if stop:
                return root, stop
            if self.foreground() != COMPONENT:
                return root, None
        return root, "home_carousel_module_not_opened_after_two_observed_taps"

    def navigate(self):
        self.adb("logcat", "-c")
        self.adb("shell", "am", "force-stop", PKG)
        launch = self.adb("shell", "am", "start", "-W", "-n", COMPONENT, timeout=40)
        self.result["actions"].append({"at_s": self.elapsed(), "action": "public_launcher", "component": COMPONENT, "am_start_status_ok": "Status: ok" in launch})
        root = None
        for _ in range(6):
            time.sleep(3)
            root = self.screen("launcher_wait")
            if self.clear_system_overlay(root):
                continue
            stop = self.blocker(root)
            if stop:
                return stop
            live = self.find(root, names=("live tv",))
            if live is not None:
                if not self.playlist_initialized:
                    root, reason = self.initialize_existing_playlist(root)
                    if reason:
                        return reason
                    live = self.find(root, names=("live tv",))
                    if live is None:
                        return "live_tv_unavailable_after_existing_playlist_selection"
                root, reason = self.open_home_module(root, "live tv", "open_live_tv")
                if reason:
                    return reason
                break
        else:
            return "public_live_tv_entry_unavailable"
        selected_playlist = False
        selected_categories = set()
        public_refresh_used = False
        direct_count = 1
        # Chaque action repose sur un noeud actuellement observé, jamais sur une
        # coordonnée mémorisée ni sur un tap aléatoire du premier élément.
        for step in range(10):
            time.sleep(3 if step else 8)
            root = self.screen("live_tv_after_action")
            if self.clear_system_overlay(root):
                continue
            stop = self.blocker(root)
            if stop:
                return stop
            if root is None:
                continue
            servers = self.find(root, ids=("server_list",))
            if servers is not None:
                if selected_playlist:
                    return "existing_playlist_did_not_open_live_tv"
                tiles = [n for n in servers.iter("node") if n.get("resource-id", "").endswith(":id/existing_portal_layout") and bounds(n)]
                online = [n for n in tiles if any(norm(c.get("text", "")) == "currently online" for c in n.iter("node"))]
                choice = online[0] if len(online) == 1 else tiles[0] if len(tiles) == 1 else None
                if choice is None:
                    return "no_unambiguous_existing_playlist"
                self.tap(choice, "select_existing_online_playlist_no_edits")
                selected_playlist = True
                continue
            live = self.find(root, names=("live tv",))
            if live is not None and direct_count < 2:
                root, reason = self.open_home_module(root, "live tv", "open_live_tv_after_existing_playlist")
                if reason:
                    return reason
                direct_count += 1
                continue
            candidates = []
            # Un titre de catégorie n'est pas assimilé à une chaîne. On limite
            # la recherche au conteneur de chaînes ou à ses identifiants.
            channel_container = self.find(root, ids=("live_tv_channels_list_view", "channels_list", "channel_list", "channels_list_view", "chan_list"))
            scope = channel_container.iter("node") if channel_container is not None else (n for n in root.iter("node") if re.search(r"chan_name|channel.*(?:name|title)|(?:name|title).*channel", n.get("resource-id", "")))
            for n in scope:
                label = norm(n.get("text", ""))
                if not bounds(n) or BAD.search(label):
                    continue
                for rank, (brand, pattern) in enumerate(CHANNELS):
                    if re.search(pattern, label):
                        candidates.append((rank, brand, n))
                        break
            if candidates:
                _, brand, target = sorted(candidates, key=lambda x: x[0])[0]
                self.result["selected_public_channel_match"] = brand
                self.tap(target, "play_observed_general_or_demo_channel", brand)
                time.sleep(7)
                root = self.screen("after_channel_selection")
                if self.clear_system_overlay(root):
                    root = self.screen("after_system_prompt")
                stop = self.blocker(root)
                if stop:
                    return stop
                full = self.find(root, ids=("fullscreen_button",), names=("full screen", "fullscreen"))
                if full is not None:
                    self.tap(full, "fullscreen_observed_control", "fullscreen")
                    root = self.screen("after_fullscreen")
                    self.clear_system_overlay(root)
                else:
                    surface = self.find(root, ids=("surfaceView",))
                    box = bounds(surface) if surface is not None else None
                    screen_size = self.result["screens"][-1].get("screen_px", [1920, 1080])
                    if box and surface.get("clickable") == "true" and (box[2]-box[0])*(box[3]-box[1]) < screen_size[0]*screen_size[1]*.75:
                        self.tap(surface, "fullscreen_by_observed_small_video_surface")
                        root = self.screen("after_surface_fullscreen")
                        self.clear_system_overlay(root)
                return self.measure()
            categories = []
            for n in root.iter("node"):
                rid = n.get("resource-id", "").split(":id/")[-1]
                label = norm(n.get("text", ""))
                if rid not in ("cat_name", "category_name", "category_title", "cat_title") or not bounds(n) or BAD.search(label):
                    continue
                for rank, (kind, pattern) in enumerate(CATTERNS):
                    if re.search(pattern, label) and kind not in selected_categories:
                        categories.append((rank, kind, n))
                        break
            if categories and len(selected_categories) < 3:
                _, kind, target = sorted(categories, key=lambda x: x[0])[0]
                selected_categories.add(kind)
                self.tap(target, "open_observed_general_category", kind)
                continue
            if step >= 5:
                refresh = self.find(root, names=("refresh", "reload", "refresh channels", "reload channels"), ids=("refresh_button", "reload_button"))
                if refresh is not None and not public_refresh_used:
                    self.tap(refresh, "refresh_observed_public_channel_list_once")
                    public_refresh_used = True
                    continue
                category_nodes = [n for n in root.iter("node") if n.get("resource-id", "").endswith(":id/cat_name") and bounds(n)]
                system_categories_only = bool(category_nodes) and all(norm(n.get("text", "")) in ("favorite", "favorites", "recents", "recent") for n in category_nodes)
                channel_nodes = [n for n in channel_container.iter("node") if n.get("text", "").strip()] if channel_container is not None else None
                self.result["empty_list_observation"] = {"existing_playlist_selected": self.playlist_initialized, "system_categories_only": system_categories_only, "visible_channel_text_count": len(channel_nodes) if channel_nodes is not None else None, "public_refresh_visible": refresh is not None, "public_refresh_used": public_refresh_used}
                if system_categories_only and channel_nodes == []:
                    return "empty_channel_list_after_existing_playlist_selection"
                return "no_safe_observable_channel_after_live_tv"
        return "live_tv_navigation_limit"


    def initialize_existing_playlist(self, root):
        # Le premier parcours a montré FAVORITE / RECENTS sans chaîne. Il est
        # nécessaire de sélectionner la liste déjà présente par l'UI publique.
        # Un simple choix local ne crée ni ne modifie aucun portail distant.
        change = self.find(root, names=("change server",))
        if change is None:
            return root, "public_change_server_entry_unavailable"
        root, reason = self.open_home_module(root, "change server", "open_existing_playlist_selector")
        if reason:
            return root, reason
        servers = self.find(root, ids=("server_list",))
        if servers is None:
            return root, "public_server_list_not_visible"
        tiles = [n for n in servers.iter("node") if n.get("resource-id", "").endswith(":id/existing_portal_layout") and bounds(n)]
        online = [n for n in tiles if any(norm(c.get("text", "")) == "currently online" for c in n.iter("node"))]
        choice = online[0] if len(online) == 1 else tiles[0] if len(tiles) == 1 else None
        self.result["existing_playlist_selection"] = {"visible_tile_count": len(tiles), "visible_online_tile_count": len(online), "selected_unambiguous_existing_tile": choice is not None}
        if choice is None:
            return root, "no_unambiguous_existing_playlist"
        self.tap(choice, "select_existing_online_playlist_no_edits")
        self.playlist_initialized = True
        selection_time = self.started + self.result["actions"][-1]["at_s"]
        deadline = selection_time + 120
        self.result["playlist_load_observations"] = []
        # Le run précédent montrait un spinner de connexion encore visible.
        # Ne jamais envoyer Back pendant cette attente : il pourrait interrompre
        # le chargement. On borne l'observation à deux minutes sans le masquer.
        while time.monotonic() < deadline:
            time.sleep(min(8, max(0, deadline - time.monotonic())))
            root = self.screen("waiting_for_existing_playlist_connection")
            if self.clear_system_overlay(root):
                continue
            stop = self.blocker(root)
            if stop:
                return root, stop
            spinner = next((n for n in root.iter("node") if n.get("resource-id") == PKG + ":id/connecting_indicator_player" and bounds(n)), None) if root is not None else None
            self.result["playlist_load_observations"].append({"seconds_since_selection": round(time.monotonic()-selection_time, 2), "connection_indicator_present": spinner is not None, "activity": self.foreground()})
            self.flush()
            if spinner is not None:
                continue
            if self.find(root, names=("live tv",)) is not None:
                return root, None
            if self.find(root, ids=("server_list",)) is not None:
                self.result["actions"].append({"at_s": self.elapsed(), "action": "public_back_key", "purpose": "return_after_connection_indicator_disappeared"})
                self.adb("shell", "input", "keyevent", "KEYCODE_BACK")
                time.sleep(3)
                root = self.screen("home_after_completed_playlist_connection")
                return root, None if self.find(root, names=("live tv",)) is not None else "home_not_observed_after_completed_playlist_connection"
        self.result["playlist_connection_timeout_s"] = 120
        self.result["back_sent_while_connection_indicator_visible"] = False
        return root, "playlist_connection_not_completed_within_120s"

    def media_evidence(self):
        try:
            pid = self.adb("shell", "pidof", PKG).strip().split()[0]
            self.last_pid = pid
            alive = True
        except (RuntimeError, IndexError):
            pid = getattr(self, "last_pid", None)
            alive = False
        log_args = ["logcat", "-d"] + (["--pid=" + pid] if pid else []) + ["-v", "threadtime"]
        log = self.adb(*log_args, timeout=25)
        (self.private / "app-logcat.txt").write_text(log)
        # Les noms de moteur sont reconnus, aucun texte de message n'est publié.
        engines = []
        for engine, pattern in [("ExoPlayer", r"ExoPlayer|MediaCodecVideoRenderer"), ("VLC", r"VLC|libvlc"), ("IJK", r"IjkMediaPlayer|IJKMEDIA")]:
            if re.search(pattern, log, re.I):
                engines.append(engine)
        codecs = sorted(set(re.findall(r"\b(?:OMX|c2)\.[a-zA-Z0-9_.-]+", log)))
        # Une dimension arbitraire du journal n'est pas une résolution décodée.
        # On conserve seulement les blocs annonçant explicitement OutputFormat.
        formats = []
        for m in re.finditer(r"(?:output format|outputformat|output_format|onOutputFormatChanged)[^\n]*", log, re.I):
            line_end = log.find("\n", m.start())
            line_end = len(log) if line_end < 0 else line_end
            first = log[m.start():line_end]
            # Un bloc structuré OutputFormat peut être multi-ligne. On accepte
            # ses seules lignes contiguës ACodec/MediaCodec puis la fermeture.
            # Sans fermeture dans les 35 lignes suivantes, aucune extrapolation.
            block = first
            if "{" in first and "}" not in first:
                continuation = log[line_end:].splitlines()[1:36]
                kept = [first]
                closed = False
                for line in continuation:
                    if not re.search(r"\b(?:ACodec|MediaCodec|CCodec|ExoPlayerImplInternal)\s*:", line):
                        break
                    kept.append(line)
                    if "}" in line:
                        closed = True
                        break
                block = "\n".join(kept) if closed else first
            data = {}
            for key in ("width", "height", "crop-left", "crop-top", "crop-right", "crop-bottom", "rotation-degrees", "color-standard", "color-range", "color-transfer", "frame-rate"):
                found = re.search(r"\b" + key + r"\s*[:=]\s*(\d+(?:\.\d+)?)", block)
                if found:
                    data[key] = float(found[1]) if "." in found[1] else int(found[1])
            mime = re.search(r"video/(?:avc|hevc|vp8|vp9|av01|mpeg2|mp4v-es)", block)
            if mime:
                data["mime"] = mime[0]
            if data.get("width", 0) > 0 and data.get("height", 0) > 0 and data not in formats:
                formats.append(data)
        metrics_raw = self.adb("shell", "dumpsys", "media.metrics", timeout=25)
        (self.private / "media-metrics.txt").write_text(metrics_raw)
        # dumpsys fournit souvent des items MediaMetrics attribués à l'UID.
        # Aucun item non attribué n'entre dans les résultats de l'application.
        metrics = []
        for line in metrics_raw.splitlines():
            if not self.uid or not re.search(r"(?:uid=|uid:|uid\s*=\s*)" + self.uid + r"\b", line):
                continue
            item = {}
            for key, value in re.findall(r"(?:android\.media\.)?(?:mediacodec\.)?([\w.-]*(?:width|height|frame|drop|render|duration|error)[\w.-]*)[=:]\s*(-?\d+(?:\.\d+)?)", line, re.I):
                if len(key) < 80:
                    item[key] = float(value) if "." in value else int(value)
            if item:
                metrics.append(item)
        http_responses = []
        lines = log.splitlines()
        for line in lines:
            response = re.search(r"Unexpected response code\s+(\d{3})\b", line)
            if not response:
                continue
            # Publication limitée au code observé et à deux noms de fichiers
            # génériques. Ni hôte, ni chemin complet, ni query, ni message.
            endpoint = re.search(r"/(player_api\.php|get\.php)(?:[?\s]|$)", line)
            stamp = re.match(r"^\d{2}-\d{2}\s+(\d{2}:\d{2}:\d{2}\.\d{3})", line)
            http_responses.append({"code": int(response[1]), "endpoint_kind": endpoint[1] if endpoint else "unclassified", "log_time": stamp[1] if stamp else None})
        exceptions = []
        for index, line in enumerate(lines):
            match = re.search(r"\b((?:java|android|org|com)\.[A-Za-z0-9_.$]+(?:Exception|Error))(?=[:\s]|$)", line)
            if not match:
                continue
            frames = []
            for next_line in lines[index+1:index+24]:
                frame = re.search(r"\bat ([A-Za-z0-9_.$]+)\(", next_line)
                if frame and frame[1].startswith(("com.kkstore.fourkplayer.", "com.android.okhttp.", "java.net.", "java.util.Vector.")):
                    frames.append(frame[1])
                elif re.search(r"(?:Exception|Error):", next_line):
                    break
            entry = {"type": match[1], "filtered_stack_frames": frames}
            if entry not in exceptions:
                exceptions.append(entry)
        if pid is None:
            engines, codecs, formats, exceptions, http_responses = [], [], [], [], []
        result = {"app_process_alive": alive, "log_pid_attributed": pid is not None, "observed_engine_tags": engines, "observed_codec_names": codecs, "output_formats": formats, "attributed_media_metrics": metrics, "media_metrics_scope": "UID history; not isolated by playback session", "exceptions_without_messages_or_urls": exceptions, "http_response_events_without_urls": http_responses, "unsatisfied_link_error": "UnsatisfiedLinkError" in log, "fatal_exception": "FATAL EXCEPTION" in log, "decoder_error_signal": bool(re.search(r"DecoderInitializationException|DecoderException|MediaCodec.*error|codec.*fatal", log, re.I))}
        return result

    def measure(self):
        # Laisser disparaître les commandes visibles avant de commencer la
        # fenêtre mesurée. La lecture peut rester non prouvée : c'est un résultat.
        time.sleep(6)
        root = self.screen("before_measurement")
        if self.clear_system_overlay(root):
            time.sleep(5)
            root = self.screen("measurement_after_system_prompt")
        stop = self.blocker(root)
        if stop:
            return stop
        surfaces = []
        if root is not None:
            for n in root.iter("node"):
                box = bounds(n)
                if box and ("SurfaceView" in n.get("class", "") or n.get("resource-id", "").split(":id/")[-1] in ("video_surface", "video_view", "playerView", "surfaceView", "surface")) and (box[2] - box[0]) * (box[3] - box[1]) > 20000:
                    surfaces.append(box)
        video_box = max(surfaces, key=lambda b: (b[2] - b[0]) * (b[3] - b[1])) if surfaces else None
        layers = self.adb("shell", "dumpsys", "SurfaceFlinger", "--list").splitlines()
        video_layers = [s for s in layers if "SurfaceView" in s and PKG in s]
        self.result["video_surface"] = {"bounds_px": video_box, "candidate_layer_count": len(video_layers), "unique_app_surface_layer": len(video_layers) == 1}
        layer = video_layers[0] if len(video_layers) == 1 else None
        self.result["media_before"] = self.media_evidence()
        frames, positions, changes, samples, activities = set(), [], [], [], []
        baseline = set()
        if layer:
            raw = self.adb("shell", "dumpsys", "SurfaceFlinger", "--latency", layer)
            for line in raw.splitlines():
                row = line.split()
                if len(row) == 3 and all(s.isdigit() for s in row):
                    baseline.add(int(row[1]))
        start = time.monotonic()
        previous = None
        image_samples = []
        last_image = -20
        while time.monotonic() - start < 31:
            elapsed = time.monotonic() - start
            if layer:
                raw = self.adb("shell", "dumpsys", "SurfaceFlinger", "--latency", layer)
                rows = [line.split() for line in raw.splitlines()]
                for row in rows:
                    if len(row) == 3 and all(s.isdigit() for s in row):
                        actual = int(row[1])
                        if 0 < actual < 9223372036854775807 and actual not in baseline:
                            frames.add(actual)
            if elapsed - last_image >= 9:
                image = self.image()
                last_image = elapsed
                self.result["display_px"] = list(image.size)
                activities.append(self.foreground())
                if video_box:
                    # Une capture plein écran pourrait contenir la liste privée.
                    # Ne conserver qu'un centre de la surface réellement observée.
                    x1, y1, x2, y2 = video_box
                    cut = [x1 + (x2-x1)//8, y1 + (y2-y1)//8, x2 - (x2-x1)//8, y2 - (y2-y1)//8]
                    crop = image.crop(cut)
                    crop.save(self.private / ("session-" + str(len(self.result.get("sessions", []))) + "-video-" + str(len(image_samples)) + ".png"))
                    tiny = crop.resize((160, 90))
                    stat = ImageStat.Stat(tiny)
                    entry = {"at_s": round(elapsed, 2), "sample_rect_px": cut, "rgb_stddev": [round(x, 3) for x in stat.stddev]}
                    if previous is not None:
                        entry["mean_abs_frame_difference"] = round(sum(ImageStat.Stat(ImageChops.difference(tiny, previous)).mean) / 3, 4)
                    previous = tiny
                    image_samples.append((crop, entry))
                    samples.append(entry)
            time.sleep(.8)
        self.result["measurement_duration_s"] = round(time.monotonic() - start, 2)
        self.result["foreground_during_measurement"] = sorted(set(activities))
        self.result["media_after"] = self.media_evidence()
        root = self.screen("after_measurement")
        self.result["end_blocker"] = self.blocker(root)
        self.result["video_image_samples"] = samples
        stamps = sorted(frames)
        if len(stamps) > 2:
            gaps = [(b-a) / 1e6 for a,b in zip(stamps, stamps[1:])]
            sorted_gaps = sorted(gaps)
            self.result["surface_presentation"] = {"sample_count": len(stamps), "span_s": round((stamps[-1]-stamps[0])/1e9, 3), "presentations_per_second": round((len(stamps)-1)/((stamps[-1]-stamps[0])/1e9), 3), "interval_ms_p50": round(statistics.median(gaps), 3), "interval_ms_p95": round(sorted_gaps[min(len(gaps)-1, math.ceil(len(gaps)*.95)-1)], 3), "interval_ms_max": round(max(gaps), 3), "gaps_over_1s": sum(x>1000 for x in gaps), "source_dropped_frames": None, "qualification": "composition timestamps, not source-frame accounting"}
        else:
            self.result["surface_presentation"] = {"status": "INCERTAIN", "sample_count": len(stamps), "reason": "no attributable usable latency timestamps", "source_dropped_frames": None}
        # Une image non revue pourrait contenir un OSD privé rendu dans la
        # vidéo elle-même. Aucun pixel n'est publié automatiquement. Les images
        # brutes restent éphémères ; seules leurs mesures numériques sortent.
        decoded = bool(self.result["media_after"]["output_formats"])
        self.result["published_images"] = "none: no automatic image publication without privacy review"
        moving = sum(s.get("mean_abs_frame_difference", 0) > 1 for s in samples) >= 2
        self.result["playback_evidence"] = {"decoded_output_observed": decoded, "changing_video_surface_center": moving, "window_30s_completed": self.result["measurement_duration_s"] >= 30, "real_program_visibility_requires_review": True}
        self.result["status"] = "playback_observed_pending_visual_review" if decoded and moving else "unmeasured"
        return "measurement_completed" if decoded and moving else "video_playback_not_sufficiently_proven"


    def save_session(self, label):
        keys = ("status", "result_code", "selected_public_channel_match", "video_surface", "media_before", "media_after", "measurement_duration_s", "foreground_during_measurement", "end_blocker", "video_image_samples", "surface_presentation", "playback_evidence", "display_px")
        entry = {key: self.result[key] for key in keys if key in self.result}
        entry["selected_player_ui"] = label
        self.result.setdefault("sessions", []).append(entry)
        for name in ("app-logcat.txt", "media-metrics.txt"):
            source = self.private / name
            if source.exists():
                (self.private / ("session-" + str(len(self.result["sessions"])) + "-" + name)).write_bytes(source.read_bytes())
        self.flush()

    def engine_matrix(self):
        # L'écran de choix est une fonction publique de l'app. Le changement
        # est local au lecteur et ne touche aucune source ni liste distante.
        self.result["engine_matrix"] = []
        targets = [("Exo Player", "exo_player_checkbox"), ("Vlc Player", "vlc_player_checkbox"), ("Android Player", "android_player_checkbox")]
        default_found = False
        for label, rid in targets:
            self.adb("shell", "am", "start", "-W", "-n", COMPONENT, timeout=40)
            time.sleep(3)
            root = self.screen("engine_selection_home")
            button = self.find(root, names=("settings",))
            if button is None:
                self.result["engine_matrix"].append({"ui_player": label, "status": "unavailable", "reason": "public_settings_entry_not_visible"})
                break
            root, reason = self.open_home_module(root, "settings", "open_public_settings")
            if reason:
                self.result["engine_matrix"].append({"ui_player": label, "status": "unavailable", "reason": reason})
                break
            button = self.find(root, names=("choose live player",))
            if button is None:
                self.result["engine_matrix"].append({"ui_player": label, "status": "unavailable", "reason": "choose_live_player_not_visible"})
                break
            self.tap(button, "open_public_live_player_selector", "Choose LIVE Player")
            root = self.screen("live_player_selector")
            button = self.find(root, ids=(rid,))
            if button is None:
                self.result["engine_matrix"].append({"ui_player": label, "status": "unavailable", "reason": "player_checkbox_not_visible"})
                continue
            if button.get("checked") == "true" and not default_found and len(self.result.get("sessions", [])) == 1:
                self.result["sessions"][0]["selected_player_ui"] = label + " (initial checked choice)"
                self.result["engine_matrix"].append({"ui_player": label, "status": "initial_choice_already_measured"})
                default_found = True
                continue
            self.tap(button, "select_public_live_player_checkbox", label)
            root = self.screen("after_player_checkbox")
            after = self.find(root, ids=(rid,))
            self.result["engine_matrix"].append({"ui_player": label, "status": "selected_confirmed_by_checkbox" if after is not None and after.get("checked") == "true" else "selection_attempted_unconfirmed", "checked_after": after.get("checked") if after is not None else None})
            if after is None or after.get("checked") != "true":
                continue
            # Les champs d'une ancienne mesure ne doivent pas survivre à un
            # nouveau parcours bloqué avant le lecteur.
            for key in ("video_surface", "media_before", "media_after", "measurement_duration_s", "foreground_during_measurement", "end_blocker", "video_image_samples", "surface_presentation", "playback_evidence", "display_px"):
                self.result.pop(key, None)
            self.result["status"] = "unmeasured"
            self.result["result_code"] = self.navigate()
            self.save_session(label)
            if self.result["result_code"] in ("credential_or_pin_required", "activation_required", "subscription_expired"):
                break
        self.flush()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("apk", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("private", type=Path)
    args = parser.parse_args()
    probe = None
    try:
        probe = Probe(args.apk, args.output, args.private)
        probe.result["result_code"] = probe.navigate()
        probe.save_session("initial default")
        if probe.result["status"] == "playback_observed_pending_visual_review":
            probe.engine_matrix()
        else:
            probe.result["engine_matrix"] = [{"status": "not_started", "reason": "first_playback_not_proven"}]
    except Exception as exc:
        if probe is None:
            args.output.mkdir(parents=True, exist_ok=True)
            (args.output / "result.json").write_text(json.dumps({"status": "harness_error", "error_type": type(exc).__name__}))
        else:
            probe.result["result_code"] = "harness_error"
            probe.result["error_type"] = type(exc).__name__
            # Texte d'erreur arbitraire conservé seulement dans l'éphémère privé.
            (args.private / "error.txt").write_text(str(exc))
    finally:
        if probe:
            try:
                probe.result["final_media"] = probe.media_evidence()
            except Exception as exc:
                probe.result["final_media_error_type"] = type(exc).__name__
            probe.flush()
            print(json.dumps({"status": probe.result["status"], "result_code": probe.result.get("result_code"), "actions": len(probe.result["actions"])}))
    # Un job vert ne doit pas signifier « bonne vidéo » quand rien n'a été lu.
    if not probe or probe.result.get("result_code") == "harness_error" or probe.result["status"] == "unmeasured":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
