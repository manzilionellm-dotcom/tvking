"""Numérotation Play croissante pour le paquet ZUNO existant.

Après un import accepté par Play, reporter son code dans lastUploadedVersionCode.
Après diffusion effective seulement, avancer lastPublishedVersionCode. Un bundle
encore en examen consomme son code sans devenir une version publiée. Le prochain
code dépasse d'une unité les références Play ET les APK signés du même paquet.
Un APK de test peut déjà être installé : ignorer son compteur empêcherait
Android de considérer le bundle comme une mise à jour (à signature compatible).
L'APK tactile a sa propre réservation sous le même package. À la prochaine
numérotation, tenir aussi à jour lastSignedApkVersionCode pour ce canal.
"""
import json
import re
import sys
from pathlib import Path


def validate_version(data):
    previous = data.get("lastPublishedVersionCode")
    # Les anciens manifestes ne distinguaient pas les imports : garder leur
    # comportement tant qu'aucun code importé supplémentaire n'est renseigné.
    uploaded = data.get("lastUploadedVersionCode", previous)
    apk = data.get("lastSignedApkVersionCode", 0)
    current = data.get("versionCode")
    name = data.get("versionName")
    # bool est une sous-classe d'int en Python : refuser aussi true/false.
    if any(type(code) is not int for code in (previous, uploaded, apk, current)):
        raise ValueError("Les codes Play doivent être des entiers")
    if not 1 <= previous < current <= 2_100_000_000 or not 1 <= uploaded < current:
        raise ValueError("Code Play hors limite ou non croissant")
    if not 0 <= apk < current:
        raise ValueError("Le bundle doit dépasser les APK signés du même paquet")
    reserved_handset = data.get("reservedHandsetVersionCode")
    if "reservedHandsetVersionCode" in data and (
            type(reserved_handset) is not int or not 1 <= reserved_handset <= 2_100_000_000):
        raise ValueError("Code réservé téléphone invalide")
    next_code = max(previous, uploaded, apk) + 1
    # Un AAB adaptatif déjà construit garde son code. Si sa prochaine
    # livraison arrive sur la réservation téléphone, sauter ce numéro.
    # Après un changement de cycle, la réservation du téléphone précédent
    # reste indisponible. Ne pas la présenter comme un APK déjà signé.
    previous_reservation = data.get("previousReservedHandsetVersionCode")
    if "previousReservedHandsetVersionCode" in data and (
            type(previous_reservation) is not int or not 1 <= previous_reservation < current):
        raise ValueError("Ancienne réservation téléphone invalide")
    if next_code == previous_reservation:
        next_code += 1
    if next_code == reserved_handset:
        next_code += 1
    if current != next_code:
        raise ValueError("Un build Play avance d'une unité après les références Play et APK signées")
    if not isinstance(name, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", name):
        raise ValueError("Nom de version Play numérique requis")
    return current, name


if __name__ == "__main__":
    code, name = validate_version(json.loads(Path(sys.argv[1]).read_text()))
    # Le fichier d'environnement ne reçoit que des chiffres validés ; les
    # valeurs TV_BUILD_NUMBER/TV_VERSION_NAME de l'APK restent inchangées.
    with Path(sys.argv[2]).open("a", encoding="utf-8") as output:
        output.write(f"PLAY_VERSION_CODE={code}\nPLAY_VERSION_NAME={name}\n")
    print(f"Google Play : versionCode={code}, versionName={name}")
