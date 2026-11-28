"""The controlled counter advances at 16 fps and wraps from 255 to zero."""
import math
def forward(previous,current,seconds):
    if not previous or not current or previous[0]!=current[0] or not (0<=seconds<15):
        return False
    delta=(current[1]-previous[1])%256
    # Permit catch-up and sampling jitter. A nearby backwards value wraps almost a full clip.
    return 0<delta<=min(240,math.ceil(16*1.6*seconds)+12)
