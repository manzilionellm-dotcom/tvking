from pathlib import Path
import sys
root=Path(sys.argv[1])
p=root/'vpn-device.py'
s=p.read_text();a=s.index('    t=time.monotonic();open_picker(name)');b=s.index('    touch=time.monotonic();log.emit("receiver-touch"',a)
# This integrated workflow only requests VPN-off. Keep all independent receiver and optical receipts unchanged.
if s[a:b].count('7 MOTION LAB Renderer')<2:raise ValueError('Unexpected interaction before receiver touch')
s=s[:a]+'''    if name!="off": raise RuntimeError("The integrated diagnostic expects VPN off")
    from safe_picker import open_receiver
    t=time.monotonic()
    device=open_receiver(out,log.emit,name)
'''+s[b:]
p.write_text(s)
