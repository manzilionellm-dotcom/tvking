#!/usr/bin/env python3
"""Réutilise les règles R8 du mobile assemblé dans la seule revue Emotion.

Flutter 3.47.7 charge automatiquement android/app/proguard-rules.pro.
Sans cette copie après flutter create, R8 renomme des types Kotlin appelés
par JNI et retire les signatures génériques des notifications Gson.
"""

import argparse
import hashlib
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


# Le package reste strictement celui de revue. Un nouveau candidat porte
# un libellé distinct, choisi explicitement par sa recette de compilation.
parser = argparse.ArgumentParser()
parser.add_argument("root")
parser.add_argument("--review-label", default="Emotion TV (test 8)",
                    choices=("Emotion TV (test 8)", "Emotion TV (test 8.1)"))
args = parser.parse_args()
root = Path(args.root).resolve()
gradle = root / "android/app/build.gradle.kts"
manifest = root / "android/app/src/main/AndroidManifest.xml"
android = "http://schemas.android.com/apk/res/android"
expected_id = "com.manzilionellm.tvking.emotionreview3"
application_ids = re.findall(
    r'^\s*applicationId\s*=\s*"([^"]+)"', gradle.read_text(), re.M
)
application = ET.parse(manifest).getroot().find("application")
if application_ids != [expected_id] or application is None:
    raise SystemExit("Règles R8 réservées au package Emotion de revue")
if application.get(f"{{{android}}}label") != args.review_label:
    raise SystemExit("Libellé du candidat Emotion attendu avant la copie R8")

source = root / "ci/proguard-rules.pro"
rules = {
    line.strip()
    for line in source.read_text().splitlines()
    if line.strip() and not line.lstrip().startswith("#")
}
required = {
    "-keepnames class kotlin.** { *; }",
    "-keep class kotlin.coroutines.** { *; }",
    "-keep class kotlin.jvm.functions.** { *; }",
    "-keep class com.github.dart_lang.jni.** { *; }",
    "-keep class io.flutter.plugins.** { *; }",
    "-keepattributes Signature,Exceptions,InnerClasses,EnclosingMethod",
    "-keep class com.dexterous.** { *; }",
    "-keep class com.google.gson.reflect.TypeToken { *; }",
    "-keep class * extends com.google.gson.reflect.TypeToken",
}
missing = required - rules
if missing:
    raise SystemExit("Règles JNI/Gson absentes : " + "; ".join(sorted(missing)))

target = gradle.parent / "proguard-rules.pro"
if target.exists() and target.read_bytes() != source.read_bytes():
    raise SystemExit("Fichier R8 déjà présent et différent : revue requise")
shutil.copyfile(source, target)
digest = hashlib.sha256(target.read_bytes()).hexdigest()
print(f"Règles R8 Emotion copiées intégralement ; SHA-256 {digest}")
