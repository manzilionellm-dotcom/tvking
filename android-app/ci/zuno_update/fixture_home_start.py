"""Temporarily disable last-channel startup in a disposable UI-test fixture."""
import os
import sys
from pathlib import Path
from xml.etree import ElementTree as ET
from probe_data import PKG, PREFS, START, prefs_tree, shell, write

if os.environ.get('ANDROID_SERIAL') != 'emulator-5554' or shell('getprop ro.kernel.qemu') != '1':
    raise RuntimeError('Expected an isolated emulator.')
if shell(f'pidof {PKG} || true'):
    raise RuntimeError('Stop the disposable app before adjusting the QA setting.')
tree = prefs_tree()
entry = tree.find(f"boolean[@name='{START}']")
if entry is None:
    raise ValueError('Last-channel setting missing from seeded migration proof.')
saved = Path('lab-original-startup')
if sys.argv[1:] == ['begin']:
    saved.write_text(entry.attrib['value'])
    entry.set('value', 'false')
elif sys.argv[1:] == ['end']:
    entry.set('value', saved.read_text())
else:
    raise ValueError('Use begin or end.')
write(PREFS, ET.tostring(tree, encoding='utf-8', xml_declaration=True))
