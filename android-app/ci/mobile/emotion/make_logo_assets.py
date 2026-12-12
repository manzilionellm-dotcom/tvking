"""Nouveau logo Emotion TV (fourni par le propriétaire le 12/12/2026).

Produit, à partir du PNG fourni (fond déjà transparent) :
  - emotion-logo-master.png : logo seul, recadré, alpha nettoyé ;
  - mark.png (512 × 512) : même emprise que l'ancien logo, pour tous les
    usages existants (icône adaptative, en-têtes, ouverture) ;
  - logo-body.png, logo-pulse.png, logo-antenna-left.png,
    logo-antenna-right.png (512 × 512, même repère que mark.png) :
    calques de l'ouverture, qui se superposent exactement à mark.png ;
  - wordmark.png (1600 × 520) : logo + texte « Emotion TV » existant ;
  - launcher.png (1024 × 1024) : icône carrée historique.
Aucun pixel n'est inventé : les calques sont des découpes du logo fourni ;
seule la ligne de l'écran est remplacée, sous la ligne, par le bleu de
l'écran lui-même.
"""
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
from scipy import ndimage

SRC = Path(sys.argv[1])
OLD = Path(sys.argv[2])      # assets de l'essai 7 (wordmark AVEC l'ancienne mascotte, pour son texte)
OUT = Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)

rgba = np.asarray(Image.open(SRC).convert('RGBA')).astype(np.float32)
rgb, alpha = rgba[..., :3], rgba[..., 3] / 255.0

# 1) Alpha : l'outil de détourage a laissé l'intérieur à 99 % et des
# poussières à 3 %. On rend l'intérieur opaque et on retire les poussières,
# sans toucher à l'anticrénelage du contour.
a = np.clip((alpha - 0.04) / (0.972 - 0.04), 0, 1)
core = a > 0.05
lab, n = ndimage.label(core)
sizes = ndimage.sum(core, lab, range(1, n + 1))
keep = lab == (1 + int(np.argmax(sizes)))
keep = ndimage.binary_dilation(keep, iterations=2)
a = a * keep
ys, xs = np.where(a > 0.02)
X0, X1, Y0, Y1 = xs.min(), xs.max(), ys.min(), ys.max()
print('content bbox', X0, X1, Y0, Y1)

# 2) Couleurs de référence mesurées sur le logo.
navy_mask = (a > 0.99) & (rgb[..., 0] < 30) & (rgb[..., 1] < 45) & (rgb[..., 2] < 90) & (rgb[..., 2] > 30)
NAVY = np.median(rgb[navy_mask], axis=0)
print('navy', NAVY, int(navy_mask.sum()))

# 3) Ligne de l'écran (turquoise → menthe) : pixels à fort vert et rouge bas,
# dans l'écran. Alpha de la ligne par le canal vert entre bleu et turquoise.
tealish = (a > 0.5) & (rgb[..., 1] > 120) & (rgb[..., 0] < 170) & (rgb[..., 2] > 90)
screen_tight = ndimage.binary_fill_holes(ndimage.binary_closing(navy_mask | tealish, iterations=6))
screen = ndimage.binary_dilation(screen_tight, iterations=3)
teal_core = (a > 0.99) & (rgb[..., 1] > 200) & (rgb[..., 0] < 150) & screen
print('teal core px', int(teal_core.sum()))
# Couleur turquoise locale propagée vers les bords (plus proche voisin).
_, (iy, ix) = ndimage.distance_transform_edt(~teal_core, return_indices=True)
TEAL_LOCAL = rgb[iy, ix]
g_alpha = np.clip((rgb[..., 1] - NAVY[1]) / np.maximum(TEAL_LOCAL[..., 1] - NAVY[1], 1), 0, 1)
pulse_a = np.where(screen & (rgb[..., 0] < 170), g_alpha, 0.0) * a
pulse_a = np.where(ndimage.binary_dilation(teal_core, iterations=3), pulse_a, 0.0)
pulse_rgb = TEAL_LOCAL

# 4) Corps : la ligne est retirée, l'écran garde son bleu sous elle.
body_rgb = rgb * (1 - pulse_a[..., None]) + NAVY * pulse_a[..., None]
# Sous la ligne et sur son liseré, l'écran reprend son bleu uni.
line_region = ndimage.binary_dilation(pulse_a > 0.02, iterations=3) & screen_tight
import cv2
body_rgb[line_region] = NAVY
# Le remplissage ne voit que l'écran : hors écran, tout est déjà bleu,
# pour que l'orange du cadre ne coule pas dans l'écran.
_src = np.where(screen_tight[..., None], body_rgb, NAVY)
_u8 = np.clip(_src, 0, 255).astype(np.uint8)
_filled = cv2.inpaint(_u8, line_region.astype(np.uint8) * 255, 7, cv2.INPAINT_TELEA).astype(np.float32)
body_rgb = np.where(line_region[..., None], _filled, body_rgb)
body_a = a.copy()

# 5) Antennes : au-dessus d'une couture horizontale dans les tiges.
SEAM = int(Y0 + 0.155 * (Y1 - Y0))       # ≈ y 323 dans la source
mid = (X0 + X1) / 2 + 8                   # entre les deux tiges
yy, xx = np.mgrid[0:a.shape[0], 0:a.shape[1]]
upper = yy < SEAM
ant_left = upper & (xx < mid)
ant_right = upper & (xx >= mid)
print('seam y', SEAM, 'mid x', mid)


def to_rgba(color, alpha_map):
    out = np.dstack([np.clip(color, 0, 255), np.clip(alpha_map, 0, 1) * 255])
    return out.astype(np.float32)


layers = {
    'full': to_rgba(rgb, a),
    'body': to_rgba(body_rgb, body_a * ~upper),
    'pulse': to_rgba(pulse_rgb, pulse_a),
    'antenna-left': to_rgba(rgb, a * ant_left),
    'antenna-right': to_rgba(rgb, a * ant_right),
}

# 6) Repère 512 : même emprise et même centre que l'ancien logo.
BOX_W, BOX_H, CX, CY = 390.0, 393.0, 255.5, 264.5
cw, ch = X1 - X0 + 1, Y1 - Y0 + 1
scale = min(BOX_W / cw, BOX_H / ch)
tx = CX - scale * (X0 + cw / 2)
ty = CY - scale * (Y0 + ch / 2)
print('scale', scale, 'offset', tx, ty)


def place(layer, size, s, ox, oy):
    """Redimensionne en alpha prémultiplié (pas de liseré sombre)."""
    pm = layer.copy()
    pm[..., :3] *= pm[..., 3:4] / 255.0
    img = Image.fromarray(np.clip(pm, 0, 255).astype(np.uint8), 'RGBA')
    big = img.transform(
        size, Image.AFFINE, (1 / s, 0, -ox / s, 0, 1 / s, -oy / s),
        resample=Image.BICUBIC)
    # Le sous-échantillonnage fort se fait d'abord à 4× puis LANCZOS.
    return big


def place_hq(layer, size, s, ox, oy):
    k = 4
    big = place(layer, (size[0] * k, size[1] * k), s * k, ox * k, oy * k)
    small = big.resize(size, Image.LANCZOS)
    arr = np.asarray(small).astype(np.float32)
    al = arr[..., 3:4] / 255.0
    arr[..., :3] = np.where(al > 0, arr[..., :3] / np.maximum(al, 1e-6), 0)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), 'RGBA')


meta = {'scale512': scale, 'offset512': [tx, ty], 'seamY512': None}
for name, layer in layers.items():
    img = place_hq(layer, (512, 512), scale, tx, ty)
    fname = 'mark.png' if name == 'full' else f'logo-{name}.png'
    img.save(OUT / fname, optimize=False)
meta['seamY512'] = SEAM * scale + ty

# Pivots des antennes (bas des tiges) et centre de la flèche, repère 512.
pa = pulse_a > 0.5
pys, pxs = np.where(pa)
arrow = pa & (xx > X0 + 0.70 * cw)
ays, axs = np.where(arrow)
meta['arrowCenter512'] = [float(axs.mean() * scale + tx), float(ays.mean() * scale + ty)]
meta['pulseBox512'] = [float(pxs.min() * scale + tx), float(pys.min() * scale + ty),
                       float(pxs.max() * scale + tx), float(pys.max() * scale + ty)]
for side, m in (('left', ant_left), ('right', ant_right)):
    sel = (a > 0.5) & m & (yy >= SEAM - 6)
    sy, sx = np.where(sel)
    meta[f'pivot_{side}512'] = [float(sx.mean() * scale + tx), float(SEAM * scale + ty)]
# Hauteur de la ligne (centre) par colonne, pour la tête lumineuse.
cols = {}
for x in range(int(pxs.min()), int(pxs.max()) + 1, 6):
    col = np.where(pa[:, x])[0]
    if len(col):
        cols[int(round(x * scale + tx))] = float(col.max() * scale + ty) if x < X0 + 0.48 * cw else float(col.mean() * scale + ty)
meta['pulseHeadY512'] = cols
# Écran : boîte du bleu, repère 512.
sy, sx = np.where(screen & (a > 0.5))
meta['screenBox512'] = [float(sx.min() * scale + tx), float(sy.min() * scale + ty),
                        float(sx.max() * scale + tx), float(sy.max() * scale + ty)]
meta['navy'] = [float(v) for v in NAVY]
(OUT / 'logo-geometry.json').write_text(json.dumps(meta, indent=1))

# 7) Maître (recadré) pour l'icône et le wordmark.
master = to_rgba(rgb, a)[Y0 - 6:Y1 + 7, X0 - 6:X1 + 7]
Image.fromarray(np.clip(master, 0, 255).astype(np.uint8), 'RGBA').save(OUT / 'emotion-logo-master.png')

# 8) Wordmark 1600 × 520 : logo à la place de l'ancienne mascotte, texte
# d'origine (« Emotion » crème, « TV » ambre) conservé tel quel.
old = Image.open(OLD / 'wordmark.png').convert('RGBA')
text = np.asarray(old).copy()
text[:, :440] = 0                      # retire l'ancienne mascotte
tys, txs = np.where(text[..., 3] > 8)
TX0, TX1, TY0, TY1 = txs.min(), txs.max(), tys.min(), tys.max()
logo_h = 332.0                          # même hauteur que l'ancienne mascotte
s_w = logo_h / ch
logo_w = cw * s_w
gap = 70.0
total = logo_w + gap + (TX1 - TX0 + 1)
left = (1600 - total) / 2
mid_y = (TY0 + TY1) / 2 + 2             # logo centré sur la hauteur du texte
wm = place_hq(layers['full'], (1600, 520), s_w, left - s_w * X0, mid_y - logo_h / 2 - s_w * Y0)
shift = int(round(left + logo_w + gap - TX0))
text_img = Image.fromarray(text, 'RGBA')
canvas = Image.new('RGBA', (1600, 520), (0, 0, 0, 0))
canvas.alpha_composite(text_img, (shift, 0))
canvas.alpha_composite(wm)
canvas.save(OUT / 'wordmark.png')
meta2 = {'logoBox': [float(left), float(mid_y - logo_h / 2), float(left + logo_w), float(mid_y + logo_h / 2)],
         'textBox': [int(TX0 + shift), int(TY0), int(TX1 + shift), int(TY1)], 'textSplitX': int(TX0 + shift - gap / 2)}
(OUT / 'wordmark-geometry.json').write_text(json.dumps(meta2, indent=1))
print('wordmark', meta2)

# 9) Icône du téléphone (1024, carré arrondi bleu nuit) et bannière du
# lanceur Android TV (320 × 180, logo + nom), préparées séparément, sans
# slogan. Bleu nuit = kEmotionNight (#0E1840), fond natif du lancement.
NIGHT = (14, 24, 64)
master_img = Image.open(OUT / 'emotion-logo-master.png').convert('RGBA')


def premul_resize(img, size):
    a = np.asarray(img).astype(np.float32)
    a[..., :3] *= a[..., 3:4] / 255
    r = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8), 'RGBA').resize(size, Image.LANCZOS)
    b = np.asarray(r).astype(np.float32)
    al = b[..., 3:4] / 255
    b[..., :3] = np.where(al > 0, b[..., :3] / np.maximum(al, 1e-6), 0)
    return Image.fromarray(np.clip(b, 0, 255).astype(np.uint8), 'RGBA')


size = 1024
icon = Image.new('RGBA', (size, size), (0, 0, 0, 0))
rounded = Image.new('L', (size, size), 0)
ImageDraw.Draw(rounded).rounded_rectangle((0, 0, size - 1, size - 1), radius=230, fill=255)
icon.paste(Image.new('RGBA', (size, size), NIGHT + (255,)), (0, 0), rounded)
s_i = 0.74 * size / max(master_img.size)
lw, lh = int(round(master_img.width * s_i)), int(round(master_img.height * s_i))
icon.alpha_composite(premul_resize(master_img, (lw, lh)), ((size - lw) // 2, (size - lh) // 2))
icon.save(OUT / 'launcher.png')
wm_full = Image.open(OUT / 'wordmark.png').convert('RGBA')
ys_, xs_ = np.where(np.asarray(wm_full)[..., 3] > 8)
crop = wm_full.crop((xs_.min(), ys_.min(), xs_.max() + 1, ys_.max() + 1))
banner = Image.new('RGBA', (320, 180), NIGHT + (255,))
k = min(0.84 * 320 / crop.width, 0.56 * 180 / crop.height)
cw2, ch2 = int(round(crop.width * k)), int(round(crop.height * k))
banner.alpha_composite(premul_resize(crop, (cw2, ch2)), ((320 - cw2) // 2, (180 - ch2) // 2))
banner.convert('RGB').save(OUT / 'tv-banner.png')
print('done')
