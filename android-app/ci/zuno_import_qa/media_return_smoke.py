"""Deux contrôles indépendants sur les mêmes octets installés : galerie puis retour à chaud."""
import hashlib
import http.server
import json
import sys
import threading
import time
from pathlib import Path

import auto_direct_smoke as qa
from smoke import wait_gallery

def main(out, fixture):
    reports = {}
    failures = []
    def record(label, success, **details):
        reports[label] = dict(success=success, **details)
        print(label, json.dumps(reports[label], ensure_ascii=False), flush=True)
        (out / 'auto-media-retour.json').write_text(json.dumps(reports, ensure_ascii=False, indent=2))
        if not success:
            failures.append(label)

    # La réception est indépendante de toute ouverture de Flutter, de la détection
    # de texte ou de la première playlist : la galerie est contrôlée en premier.
    try:
        digest = hashlib.sha256((out / 'assets/Zuno-qa-recu.mp4').read_bytes()).hexdigest()
        qa.adb('shell', 'am', 'start', '-W', '-n', qa.SENDER)
        wait_gallery(digest, out)
        record('galerie', True, dossier='Movies/ZUNO', sha256_public=digest)
    except Exception as error:
        record('galerie', False, erreur=type(error).__name__)

    # Le bouton Réessayer et la capture du statut sont des contrôles d'affichage
    # séparés. Une capture ratée ne supprime pas les preuves réseau, SQLite et PID.
    before = ''
    try:
        qa.fresh_install_state()
        qa.launch(qa.DENIED)
        qa.wait_for(lambda: qa.DENIED in fixture.requests, 'Aucun accès au lien initial', seconds=90)
        qa.wait_for(lambda: qa.rows() == [], 'Une source refusée reste en base', seconds=40)
        try:
            qa.visible(out, 'refus', lambda text: ('retry' in text or 'try again' in text or 'réessayer' in text)
                       and ('another method' in text or 'autre méthode' in text), seconds=24)
            record('refus_affiche', True)
        except Exception as error:
            record('refus_affiche', False, erreur=type(error).__name__)
        before = qa.adb('shell', 'pidof', qa.PKG)
        qa.launch(qa.REPLACEMENT)
        qa.catalogue('m3u', qa.CHANNEL)
        after = qa.adb('shell', 'pidof', qa.PKG)
        assert before and before == after, 'Processus changé'
        assert fixture.requests.count(qa.REPLACEMENT) == 1, 'Nombre de requêtes inattendu'
        record('retour_apres_refus', True, gestes_dans_zuno=0, meme_processus=True,
               requetes_m3u=1, chaine_sqlite_active=qa.CHANNEL)
        try:
            qa.visible(out, 'remplacement', qa.content_visible, seconds=30)
            record('contenu_affiche', True)
        except Exception as error:
            record('contenu_affiche', False, erreur=type(error).__name__)
    except Exception as error:
        record('retour_apres_refus', False, erreur=type(error).__name__,
               demandes_remplacement=fixture.requests.count(qa.REPLACEMENT),
               demande_refusee=qa.DENIED in fixture.requests, pid_precedent=before,
               base=qa.rows(), premier_plan=qa.foreground())
        try:
            qa.read_screen(out, 'remplacement-echec')
        except Exception:
            pass
    if failures:
        raise AssertionError(', '.join(failures))

if __name__ == '__main__':
    with http.server.ThreadingHTTPServer(('127.0.0.1', 18793), qa.Provider) as server:
        server.requests = []
        server.release = threading.Event()
        server.release.set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        qa.adb('reverse', 'tcp:18793', 'tcp:18793')
        try:
            main(Path(sys.argv[1]), server)
        finally:
            server.shutdown()
