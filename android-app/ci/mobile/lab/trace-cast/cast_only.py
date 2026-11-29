"""Exercise the orignal Cast actions on the fresh fixture, once, from the checked install."""
from pathlib import Path
import sys

lab = Path(sys.argv[1])
path = lab / 'vpn-device.py'
script = path.read_text()
zap = '    from precast_zap import verify\n    phone=verify(renderer,phone,local_play)\n'
assert script.count(zap) == 1
script = script.replace(zap, '')
after = '            # Separate the three network scenarios'
assert script.count(after) == 1
script = script.replace(after,
    '            # Once the trial is over the observation can no longer affect its result.\n'
    '            from cast_boundary_reader import collect\n'
    '            collect(out)\n' + after)
path.write_text(script)
