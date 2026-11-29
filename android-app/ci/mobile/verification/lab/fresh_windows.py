"""Execute only a missing first-channel observation on a clean emulator."""
import sys
from pathlib import Path

def apply(path):
    media=Path(path)
    source=media.read_text()
    before='    for attempt in range(1,4):\n        if attempt>1:'
    after="""    requested = int(os.environ["SEVEN_FRAME_WINDOW"])
    if requested not in (2, 3):
        raise ValueError("Expected missing first-channel window 2 or 3")
    for attempt in (requested,):
"""
    # Eliminate the repeated application reset: each window already has its own fresh AVD.
    last='        source_records=[];console_records=[];stop=threading.Event()'
    assert source.count(before)==source.count(last)==1
    start=source.index(before);end=source.index(last,start)
    source=source[:start]+after+source[end:]
    old='if len(attempts)!=3 or any(not r["optical"]["ok"] for r in attempts):'
    assert source.count(old)==1
    media.write_text(source.replace(old,'if len(attempts)!=1 or attempts[0]["attempt"]!=requested or not attempts[0]["optical"]["ok"]:'))

if __name__=='__main__':
    apply(sys.argv[1])
