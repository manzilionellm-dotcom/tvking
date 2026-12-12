#!/usr/bin/env python3
"""Contrôles Android du même APK, sur listes originales et AVD jetable.

Aucune base privée n'est lue ni effacée. Les verdicts viennent de l'interface
Android et des octets du serveur local. Les durées incluent ADB/UIAutomator.
Le rollback visé est l'échec d'un AJOUT ; un refresh en place reste distinct.
"""
import argparse
import hashlib
import io
import json
import os
import re
import sys
import time
from pathlib import Path
from PIL import Image

COMMON = Path(__file__).resolve().parents[1] / 'emotion_consolidation' / 'qa'
sys.path.insert(0, str(COMMON))
from consolidation_proof import ProofDevice
from playback_benchmark import ADD, LOAD, PACKAGE, QAError, norm, sha256
from witness_server import write_json

SMALL_NAME = 'QA Small List'
LARGE_NAME = 'QA Large List'
INVALID_NAME = 'QA Invalid List'
CLOSE = ('Fermer', 'Close')
FAILED = ('Échec de l’import', 'Import failed')


class LargeListProof:
    def __init__(self, args):
        self.args = args
        self.out = args.out
        self.out.mkdir(parents=True, exist_ok=True)
        self.device = ProofDevice(args.serial, args.profile)
        self.control = args.fixture / 'fixture-control.json'
        self.state_path = args.fixture / 'fixture-state.json'
        build = json.loads(args.build.read_text())
        if (build.get('package') != PACKAGE or build.get('official') is not False
                or build.get('sha256') != sha256(args.apk)):
            raise QAError('candidate_identity_mismatch')
        installed = self.device.shell('pm', 'path', PACKAGE).strip().splitlines()
        if len(installed) != 1 or not installed[0].startswith('package:'):
            raise QAError('installed_apk_path_unverified')
        installed_hash = self.device.shell('sha256sum', installed[0][8:]).split()[0]
        if installed_hash != build['sha256']:
            raise QAError('installed_apk_bytes_differ')
        self.result = {
            'status': 'running', 'profile': args.profile,
            'candidateSourceCommit': build['sourceCommit'],
            'qaSourceCommit': os.environ.get('GITHUB_SHA'),
            'apkSha256': build['sha256'], 'installedSha256': installed_hash,
            'package': PACKAGE, 'versionCode': build.get('versionCode'),
            'physicalDevice': False, 'syntheticOnly': True,
            'playInstalled': False, 'officialReleaseAllowed': False,
            'largeSourceEntries': 25000, 'expectedCombinedActiveEntries': 25003,
            'measurement': 'Observed command-to-semantic-result bounds including ADB/UIAutomator; not native rendering latency',
            'sourceEntry': 'Field taps and ADB text injection on both profiles; not remote-only typing proof',
            'storageEvidence': 'Visible source tiles, exact active catalogue count, selected favourite and process restart; no private SQLite inspection',
            'rollbackScope': 'Failed addition of an invalid M3U; not refresh-in-place or interrupted database write',
            'checks': {},
        }
        self.stage = 'initialization'
        self.persist()

    def persist(self):
        write_json(self.out / 'large-list-proof.json', self.result)

    def snapshot(self, name):
        raw, start, finish = self.device.screenshot()
        (self.out / (name + '.png')).write_bytes(raw)
        return {'file': name + '.png', 'sha256': hashlib.sha256(raw).hexdigest(),
                'capturedMonotonicNs': finish, 'captureMs': (finish-start)/1e6}

    def state(self):
        return json.loads(self.state_path.read_text())

    def control_update(self, **fields):
        current = json.loads(self.control.read_text())
        current.update(fields)
        write_json(self.control, current)

    def request(self, kind):
        rows = [r for r in self.state()[kind + 'Requests'] if r['method'] == 'GET']
        # Le fetcher peut essayer plusieurs User-Agent sur un corps invalide.
        # Le gate concerne exclusivement sa première réponse ; les sources
        # valides gardent l'exigence stricte d'une seule requête GET.
        if kind == 'invalid':
            if not rows or rows[0]['id'] != 1:
                raise QAError('invalid_first_fixture_request_not_verified')
        elif len(rows) != 1:
            raise QAError(kind + '_single_fixture_request_not_verified')
        if rows[0]['timedOut']:
            raise QAError(kind + '_fixture_timeout')
        if rows[0].get('failure'):
            raise QAError(kind + '_fixture_response_failed')
        return rows[0]

    def wait_request(self, kind, phase, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            rows = [r for r in self.state()[kind + 'Requests'] if r['method'] == 'GET']
            if rows:
                row = self.request(kind)
                if row['phase'] == phase:
                    return row
            time.sleep(.1)
        raise QAError(kind + '_fixture_phase_not_observed')

    def gate_open(self, kind):
        row = self.request(kind)
        if row['complete'] or not row['incomplete'] or row['bytesSent'] >= row['totalBytes']:
            raise QAError(kind + '_download_already_complete')
        phases = {'large': ('waiting_stage_1', 'waiting_stage_2'),
                  'invalid': ('waiting_invalid_release',)}
        if row['phase'] not in phases.get(kind, ()):
            raise QAError(kind + '_controlled_gate_not_open')
        return {key: row[key] for key in ('id', 'bytesSent', 'totalBytes', 'phase')}

    def check(self, name, value):
        self.result['checks'][name] = value
        self.persist()
        print(json.dumps({'check': name, 'status': value.get('status')}), flush=True)

    def fill_field(self, labels, value):
        tree = self.device.wait(labels, timeout=15)
        anchor = self.device.bounds(self.device.matches(tree, labels)[0])
        # Le champ TV readonly devient un vrai EditText seulement après tap.
        candidates = [n for n in tree.iter('node') if self.device.bounds(n)
            and self.device.bounds(n)[1] >= anchor[3]
            and self.device.bounds(n)[0] >= anchor[0]
            and (n.get('class') == 'android.widget.EditText'
                 or n.get('focusable') == 'true')]
        if not candidates:
            raise QAError('source_field_unavailable')
        field = min(candidates, key=lambda n: self.device.bounds(n)[1])
        self.device.tap(*self.device.center(self.device.bounds(field)))
        end = time.monotonic() + 15
        while time.monotonic() < end:
            tree = self.device.tree()
            fields = [n for n in tree.iter('node')
                if n.get('class') == 'android.widget.EditText' and n.get('focused') == 'true']
            if fields:
                break
        else:
            raise QAError('source_field_not_editable')
        # Aucune source préexistante à remplacer dans cet AVD neuf. Le dernier
        # formulaire réussi est vidé par l'app ; ne jamais concaténer un lien.
        existing = fields[0].get('text', '')
        hints = ('http://serveur.com/get.php?username=…',
                 'Défaut : "Ma source"', 'Default: "My source"')
        if existing and existing not in hints:
            raise QAError('source_field_unexpected_existing_value')
        self.device.shell('input', 'text', value.replace(' ', '%s'))
        tree = self.device.tree()
        if not any(n.get('class') == 'android.widget.EditText'
                and n.get('text') == value for n in tree.iter('node')):
            raise QAError('source_field_text_not_verified')
        self.device.key('KEYCODE_BACK')

    def begin_import(self, role, name):
        self.device.choose(ADD)
        self.fill_field(('M3U URL', 'URL M3U'),
                        f'http://127.0.0.1:18472/{role}.m3u')
        self.fill_field(('Name (optional)', 'Nom (optionnel)'), name)
        origin = time.monotonic_ns()
        self.device.choose(LOAD)
        return origin

    def all_group(self, expected, timeout=90):
        end = time.monotonic() + timeout
        last = None
        while time.monotonic() < end:
            tree = self.device.tree()
            for node in tree.iter('node'):
                if not self.device.bounds(node):
                    continue
                for label in self.device.text(node).splitlines():
                    found = re.fullmatch(r'(?:toutes les chaines|all channels)\s*·\s*([\d\s,]+)', norm(label))
                    if found:
                        last = int(re.sub(r'[^0-9]', '', found.group(1)))
                        if last == expected:
                            return label
            time.sleep(.2)
        raise QAError('active_catalogue_count_not_verified')

    def back_to_channels(self, expected):
        for _ in range(4):
            tree = self.device.tree()
            if self.device.matches(tree, ('Chaînes', 'Channels')):
                try:
                    return self.all_group(expected, timeout=4)
                except QAError:
                    pass
            self.device.key('KEYCODE_BACK')
        raise QAError('channels_return_unavailable')

    def close_banner(self):
        tree = self.device.tree()
        if self.device.matches(tree, CLOSE):
            self.device.dismiss_import_banner(CLOSE)

    def progress_at_gate(self, kind, expected_bytes):
        end = time.monotonic() + 18
        while time.monotonic() < end:
            gate = self.gate_open(kind)
            tree = self.device.tree()
            for node in tree.iter('node'):
                for label in self.device.text(node).splitlines():
                    label = norm(label)
                    match = re.search(r'([\d\s]+)\s+(?:ko|kb)\b', label)
                    count = re.search(r'([\d\s]+)\s+(?:chaines|channels)\b', label)
                    if match and count:
                        display = int(re.sub(r'\s', '', match.group(1))) * 1024
                        if abs(display - expected_bytes) <= 1024:
                            return {'displayedBytesUpper': display,
                                'displayPrecisionBytes': 1024,
                                'displayedChannels': int(re.sub(r'\s', '', count.group(1))),
                                'server': gate, 'observedMonotonicNs': time.monotonic_ns(),
                                'screenshot': self.snapshot(kind + '-progress-' + str(expected_bytes))}
            time.sleep(.2)
        raise QAError(kind + '_real_byte_progress_not_observed')

    def selected_channel(self, name):
        label = self.device.channel(name)
        tree = self.device.wait((label,), timeout=12)
        node = self.device.matches(tree, (label,))[0]
        return node.get('selected') == 'true' and (
            self.args.profile != 'tv' or node.get('focused') == 'true')

    def favorite(self, create=False):
        self.device.group('Emotion Witness', 3, 'QA Witness B')
        self.device.choose((self.device.channel('QA Witness B'),), activate=False)
        if create:
            self.device.choose(('Ajouter aux favoris', 'Add to favorites'))
        self.device.wait(('Retirer des favoris', 'Remove from favorites'), timeout=12)
        tree = self.device.tree()
        groups = [line for n in tree.iter('node') if self.device.bounds(n)
            for line in self.device.text(n).splitlines()
            if re.fullmatch(r'(?:favoris|favorites)\s*·\s*1', norm(line))]
        if not groups:
            raise QAError('one_favourite_group_not_verified')
        self.device.choose((groups[0],))
        self.device.channel('QA Witness B')
        return {'status': 'passed', 'channel': 'QA Witness B',
                'visibleFavouriteCount': 1, 'source': SMALL_NAME,
                'screenshot': self.snapshot('favorite-' + self.stage)}

    def search(self, query, expected, label):
        self.device.choose(('Recherche', 'Rechercher', 'Search'))
        end = time.monotonic() + 12
        while time.monotonic() < end:
            tree = self.device.tree()
            fields = [n for n in tree.iter('node') if self.device.bounds(n)
                and n.get('class') == 'android.widget.EditText']
            if fields:
                break
        else:
            raise QAError('search_field_unavailable')
        field = next((f for f in fields if f.get('focused') == 'true'), fields[0])
        if field.get('focused') != 'true':
            self.device.tap(*self.device.center(self.device.bounds(field)))
        origin = time.monotonic_ns()
        self.device.shell('input', 'text', query.replace(' ', '%s'))
        # Retour ferme le clavier ; le résultat attendu est distinct du texte
        # saisi, pour qu'un champ de saisie ne puisse jamais valider le test.
        self.device.key('KEYCODE_BACK')
        end = time.monotonic() + 25
        while time.monotonic() < end:
            tree = self.device.tree()
            candidates = [n for n in self.device.matches(tree, (expected,))
                if n.get('class') != 'android.widget.EditText']
            if candidates:
                elapsed = (time.monotonic_ns()-origin)/1e6
                proof = {'status': 'passed', 'query': query, 'expected': expected,
                    'observedUpperMs': round(elapsed, 3),
                    'screenshot': self.snapshot(label)}
                self.device.key('KEYCODE_BACK')
                return proof
        raise QAError('expected_search_result_not_observed')

    def during_import(self):
        before = self.gate_open('large')
        self.device.choose((self.device.channel('QA Idle'),), activate=False)
        action = self.device.selection('QA Witness B')
        origin = time.monotonic_ns()
        action()
        verified = self.selected_channel('QA Witness B')
        navigation = {'status': 'passed' if verified else 'failed',
            'observedUpperMs': round((time.monotonic_ns()-origin)/1e6, 3),
            'input': 'D-pad' if self.args.profile == 'tv' else 'tap',
            'selected': 'QA Witness B', 'screenshot': self.snapshot('during-import-navigation')}
        if not verified:
            raise QAError('old_catalogue_navigation_during_import_failed')
        search = self.search('Witness B', 'QA Witness B', 'during-import-search')
        self.back_to_channels(3)
        after = self.gate_open('large')
        return {'status': 'passed', 'serverBefore': before, 'serverAfter': after,
            'oldActiveCatalogueCount': 3, 'navigation': navigation, 'search': search,
            'scope': 'Old active catalogue navigated and searched while the new response was incomplete'}

    def large_navigation(self):
        label = self.all_group(25003)
        self.device.choose((label,))
        first = self.device.channel('QA Idle')
        self.device.choose((first,), activate=False)
        tree = self.device.tree()
        def names(tree):
            return sorted({line for n in tree.iter('node') if self.device.bounds(n)
                for line in self.device.text(n).splitlines()
                if re.fullmatch(r'(?:chaine|channel)\s+\d+\s*·\s*qa (?:idle|witness [ab]|bulk \d+)', norm(line))})
        before = names(tree)
        raw, _, _ = self.device.screenshot()
        width, height = Image.open(io.BytesIO(raw)).size
        first_box = self.device.bounds(self.device.matches(tree, (first,))[0])
        x = self.device.center(first_box)[0]
        origin = time.monotonic_ns()
        count = 12 if self.args.profile == 'tv' else 4
        for _ in range(count):
            if self.args.profile == 'tv':
                self.device.key('KEYCODE_DPAD_DOWN')
            else:
                self.device.shell('input', 'swipe', str(x), str(int(height*.78)),
                    str(x), str(int(height*.35)), '250')
        moved = self.device.tree()
        after = names(moved)
        focus = any(n.get('focused') == 'true' and n.get('selected') == 'true'
            and self.device.bounds(n) and re.search(r'(?:chaine|channel)\s+\d+\s*·\s*qa ', norm(self.device.text(n)))
            for n in moved.iter('node'))
        passed = before != after and bool(after) and (self.args.profile != 'tv' or focus)
        screenshot = self.snapshot('large-navigation-scrolled')
        for _ in range(count):
            if self.args.profile == 'tv':
                self.device.key('KEYCODE_DPAD_UP')
            else:
                self.device.shell('input', 'swipe', str(x), str(int(height*.35)),
                    str(x), str(int(height*.78)), '250')
        self.device.channel('QA Idle')
        return {'status': 'passed' if passed else 'failed',
            'outwardCommands': count, 'returnCommands': count,
            'observedJourneyMs': round((time.monotonic_ns()-origin)/1e6, 3),
            'beforeVisibleRows': before, 'afterVisibleRows': after,
            'selectedFocusVisible': focus if self.args.profile == 'tv' else None,
            'screenshot': screenshot,
            'scope': 'Observed change of visible rows and return; not all 25,000 rows scrolled and not a frame-rate measurement'}

    def source_inventory(self, label):
        self.device.choose(('Accueil', 'Home'))
        self.device.choose(('Mes listes', 'Mes playlists', 'My playlists'))
        observed = {}
        invalid_seen = False
        for attempt in range(4):
            tree = self.device.tree()
            titles = [(wanted, anchor) for wanted in (SMALL_NAME, LARGE_NAME, INVALID_NAME)
                for anchor in self.device.matches(tree, (wanted,))]
            for wanted, count in ((SMALL_NAME, 3), (LARGE_NAME, 25000)):
                for role, anchor in titles:
                    if role != wanted:
                        continue
                    top = self.device.bounds(anchor)[1]
                    following = [self.device.bounds(other)[1] for name, other in titles
                        if name != wanted and self.device.bounds(other)[1] > top]
                    bottom = min(following) if following else float('inf')
                    # Les Containers Flutter ne sont pas forcément des nœuds
                    # Android : associer titre, compteur et bouton de la même
                    # ligne verticale, bornée par le titre de la liste suivante.
                    row_nodes = [n for n in tree.iter('node') if self.device.bounds(n)
                        and top <= self.device.bounds(n)[1] < bottom]
                    lines = {norm(line) for n in row_nodes
                        for line in self.device.text(n).splitlines()}
                    active = bool(lines.intersection(map(norm, ('Désactiver', 'Disable'))))
                    inactive = bool(lines.intersection(map(norm, ('Activer cette playlist', 'Use this playlist'))))
                    amounts = []
                    for line in lines:
                        match = re.search(r'([\d\s,]+)\s+(?:chaines|channels)\b', line)
                        if match:
                            amounts.append(int(re.sub(r'[^0-9]', '', match.group(1))))
                    if active != inactive and count in amounts:
                        observed[wanted] = {'storedTileVisible': True, 'active': active,
                            'storedChannelCount': count, 'titleBounds': self.device.bounds(anchor)}
            invalid_seen |= bool(self.device.matches(tree, (INVALID_NAME,)))
            self.snapshot(label + '-sources-' + str(attempt))
            if attempt < 3:
                raw, _, _ = self.device.screenshot()
                width, height = Image.open(io.BytesIO(raw)).size
                # Inspection d'inventaire : balayage de préparation explicite,
                # sans le présenter comme validation de navigation TV D-pad.
                self.device.shell('input', 'swipe', str(width//2), str(int(height*.82)),
                    str(width//2), str(int(height*.35)), '300')
        passed = (set(observed) == {SMALL_NAME, LARGE_NAME}
            and all(row['active'] for row in observed.values()) and not invalid_seen)
        self.device.key('KEYCODE_BACK')
        self.device.key('KEYCODE_BACK')
        self.back_to_channels(25003)
        return {'status': 'passed' if passed else 'failed', 'sources': observed,
            'invalidSourceTileObserved': invalid_seen,
            'inspectionInput': 'UI scan with setup swipes on both formats; no remote-only inventory claim'}

    def run(self):
        self.device.launch()
        self.stage = 'small_source_and_favourite'
        self.begin_import('small', SMALL_NAME)
        self.all_group(3)
        small = self.request('small')
        if not small['complete'] or small['bytesSent'] != small['totalBytes']:
            raise QAError('small_transfer_not_complete')
        self.close_banner()
        initial = self.favorite(create=True)
        initial['sourceTransferBytes'] = small['bytesSent']
        self.check(self.stage, initial)
        self.device.choose((self.all_group(3),))

        self.stage = 'large_import_progress'
        origin = self.begin_import('large', LARGE_NAME)
        self.wait_request('large', 'waiting_stage_1')
        first = self.progress_at_gate('large', 256*1024)
        self.control_update(largeStage=1)
        self.wait_request('large', 'waiting_stage_2')
        second = self.progress_at_gate('large', 768*1024)
        if second['displayedBytesUpper'] <= first['displayedBytesUpper']:
            raise QAError('displayed_import_bytes_not_increasing')
        self.check(self.stage, {'status': 'passed', 'observations': [first, second],
            'scope': 'Two byte amounts observed while a controlled response remained incomplete; not an animated progress bar heuristic'})

        self.stage = 'usable_during_import'
        self.check(self.stage, self.during_import())
        self.control_update(largeStage=2)
        self.all_group(25003, timeout=180)
        transfer = self.request('large')
        if not transfer['complete'] or transfer['bytesSent'] != transfer['totalBytes']:
            raise QAError('large_transfer_not_complete')
        self.check('complete_large_catalogue', {'status': 'passed',
            'largeSourceEntries': 25000, 'combinedActiveEntries': 25003,
            'loadInvocationToCatalogueObservedMs': round((time.monotonic_ns()-origin)/1e6, 3),
            'durationScope': 'Includes imposed server pauses, form-button navigation and UI polling; not parser time',
            'screenshot': self.snapshot('large-catalogue-ready')})
        self.close_banner()
        self.stage = 'favourite_after_large_import'
        self.check(self.stage, self.favorite())
        self.device.choose((self.all_group(25003),))
        self.stage = 'large_navigation'
        self.check(self.stage, self.large_navigation())
        self.stage = 'large_search'
        searches = []
        for index in (123, 12500, 25000):
            try:
                searches.append(self.search(f'{index:05d}', f'QA Bulk {index:05d}', f'large-search-{index:05d}'))
            except QAError as error:
                searches.append({'status': 'blocked', 'query': f'{index:05d}',
                    'expected': f'QA Bulk {index:05d}', 'failure': str(error),
                    'observedUpperMs': None})
                self.check(self.stage, {'status': 'blocked', 'requestedAttempts': 3,
                    'attempts': len(searches), 'observations': searches})
                raise
            self.back_to_channels(25003)
            self.check(self.stage, {'status': 'running', 'requestedAttempts': 3,
                'attempts': len(searches), 'observations': searches})
        self.check(self.stage, {'status': 'passed', 'requestedAttempts': 3, 'attempts': len(searches),
            'successes': len(searches), 'observations': searches,
            'scope': 'Three exact expected results, including the last entry; no percentile or physical-speed claim'})
        self.stage = 'sources_after_large_import'
        self.check(self.stage, self.source_inventory('after-large'))

        self.stage = 'invalid_import_preserves_active_catalogue'
        self.begin_import('invalid', INVALID_NAME)
        self.wait_request('invalid', 'waiting_invalid_release')
        incomplete = self.gate_open('invalid')
        self.all_group(25003, timeout=8)
        self.control_update(invalidRelease=True)
        self.device.wait(FAILED, timeout=90)
        invalid_requests = [r for r in self.state()['invalidRequests']
                            if r['method'] == 'GET']
        # Corps invalide : les tentatives supplémentaires sont attendues dans
        # la rotation UA, mais aucune ne doit être tronquée ou en timeout.
        # Toutes proviennent du même endpoint synthétique sans entrée média.
        if (not invalid_requests or invalid_requests[0]['id'] != 1
                or any(not r['complete'] or r['incomplete'] or r['timedOut']
                       or r.get('failure') or r['phase'] != 'complete'
                       or r['totalBytes'] <= 0 or r['bytesSent'] != r['totalBytes']
                       for r in invalid_requests)):
            raise QAError('invalid_responses_not_all_complete')
        self.all_group(25003, timeout=15)
        self.check(self.stage, {'status': 'passed', 'incompleteBeforeRelease': incomplete,
            'errorVisible': True, 'activeCatalogueCountAfterError': 25003,
            'invalidResponseAttempts': len(invalid_requests),
            'invalidResponses': [{key: r[key] for key in
                ('id', 'bytesSent', 'totalBytes', 'phase', 'complete', 'timedOut')}
                for r in invalid_requests],
            'screenshot': self.snapshot('invalid-import-error')})
        self.stage = 'favourite_after_invalid_import'
        self.check(self.stage, self.favorite())
        self.stage = 'sources_after_invalid_import'
        self.check(self.stage, self.source_inventory('after-invalid'))

        self.stage = 'process_restart_persistence'
        self.device.stop()
        time.sleep(1)
        self.device.launch()
        self.all_group(25003, timeout=90)
        favourite = self.favorite()
        self.check(self.stage, {'status': 'passed', 'activeCatalogueCount': 25003,
            'favourite': favourite, 'scope': 'Force-stop and relaunch with no clear/uninstall; not OS power loss or a Play update'})
        self.stage = 'sources_after_restart'
        self.check(self.stage, self.source_inventory('after-restart'))
        passed = all(value.get('status') == 'passed' for value in self.result['checks'].values())
        self.result['status'] = 'passed_on_emulator_only' if passed else 'blocked'
        self.persist()
        return 0 if passed else 1


def main():
    parser = argparse.ArgumentParser()
    for arg in ('apk', 'build', 'out', 'fixture'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--profile', choices=('phone', 'tv'), required=True)
    parser.add_argument('--serial', required=True)
    args = parser.parse_args()
    proof = None
    try:
        proof = LargeListProof(args)
        return proof.run()
    except Exception as error:
        failure = str(error) if isinstance(error, QAError) else 'harness_' + type(error).__name__
        if proof is not None:
            proof.result.update(status='blocked', blockedAt=proof.stage, failure=failure)
            proof.result['lastNavigation'] = proof.device.last_navigation
            try:
                proof.result['failureScreenshot'] = proof.snapshot('blocked')
            except Exception:
                pass
            try:
                # Seulement les libellés de notre scénario et les états de
                # focus. Aucun champ saisi, lien, en-tête ou dump XML intégral.
                safe = []
                for node in proof.device.tree().iter('node'):
                    labels = [line for line in proof.device.text(node).splitlines()
                        if norm(line).startswith(('qa ', 'chaine ', 'channel ',
                            'toutes les chaines', 'all channels', 'favoris', 'favorites'))
                        or norm(line) in set(map(norm, (*ADD, *LOAD, *CLOSE, *FAILED,
                            'Recherche', 'Rechercher', 'Search', 'Accueil', 'Home',
                            'Mes listes', 'Mes playlists', 'My playlists', 'Désactiver', 'Disable')))]
                    if labels:
                        safe.append({'labels': labels, 'bounds': proof.device.bounds(node),
                            'focused': node.get('focused'), 'selected': node.get('selected')})
                proof.result['visibleScenarioNodesAtFailure'] = safe
            except Exception:
                pass
            proof.persist()
        else:
            args.out.mkdir(parents=True, exist_ok=True)
            write_json(args.out / 'large-list-proof.json', {'status': 'blocked',
                'blockedAt': 'identity_or_runtime', 'failure': failure,
                'officialReleaseAllowed': False})
        print(json.dumps({'status': 'blocked', 'stage': proof.stage if proof else 'initialization',
                          'failure': failure}), flush=True)
        return 1
    finally:
        if proof is not None:
            proof.control_update(largeStage=2, invalidRelease=True)
            proof.device.stop()


if __name__ == '__main__':
    raise SystemExit(main())
