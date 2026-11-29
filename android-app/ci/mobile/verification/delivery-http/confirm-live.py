"""Prepare Cast from a confirmed synthetic Direct row, retaining the official receiver controls."""
from pathlib import Path
import sys
base = Path(sys.argv[1])
path = base/'extended_ui.py'
text = path.read_text()
start = text.index('    from poster_probe import poster,screen', text.index('def cast_fixture_phone('))
end = text.index('    try:return observe("A",25)', start)
old = text[start:end]
assert 'tap(picnode)' in old and 'poster(screen(),"movie")' in old and 'open_fixture_group("LABGROUP000",r"LAB00000A")' in old
new = '''    from labui import caption
    from one_install import emit
    # Use the visible Direct row selected by name in the controlled group.
    # Click uses the accessibility action or the application's logical bounds.
    node=open_fixture_group("LABGROUP000",r"\\bLAB00000A\\b")
    identified=bool(re.search(r"\\bLAB00000A\\b",caption(node),re.I))
    emit("cast-preparation-row",expected_visible=identified)
    if not identified:
        raise RuntimeError("Designated live row not visible")
    click(node)
    emit("cast-preparation-touch",dispatched=True)
    clear_playback_intros(3)
'''
path.write_text(text[:start]+new+text[end:])
