"""Find the bench stripe in a composited screenshot, with no player-specific coordinates."""
import sys
import zlib
import numpy as np
from PIL import Image


def locate(image):
    gray=np.array(image.convert("L"))
    offsets=np.arange(42)-.5
    for y in range(4,len(gray)-4,6):
        row=gray[y].astype(int)
        mask=row>195
        edges=np.diff(mask.astype(int),prepend=0,append=0)
        starts=np.flatnonzero(edges==1)
        ends=np.flatnonzero(edges==-1)
        for left,right in zip(starts,ends):
            w=right-left
            if not 4<=w<=80 or left<w or row[left-2]>70: continue
            for width in np.arange(w-.95,w+1,.10):
                coords=np.rint(left+offsets*width).astype(int)
                if coords[0]<0 or coords[-1]>=len(row): continue
                samples=row[coords]
                if samples[0]>65 or samples[1]<195 or np.any((samples>70)&(samples<185)): continue
                bits=samples[2:]>128
                data=np.packbits(bits).tobytes()
                if not 1<=data[0]<=6 or zlib.crc32(data[:4]) & 255 != data[4]: continue
                if not np.all((gray[y-3,coords]>128)==(samples>128)) or not np.all((gray[y+3,coords]>128)==(samples>128)): continue
                return dict(channel=data[0],frame=int.from_bytes(data[1:4],"big"),stripe_y=y,
                            stripe_first_white_x=int(left),cell_px=round(width,2))
    return None

if __name__=="__main__":
    print(locate(Image.open(sys.argv[1])))
