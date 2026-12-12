#!/usr/bin/env python3
"""Calques dérivés de mark.png pour le clin d'œil de la mascotte.

Les trois calques ont exactement la taille et le repère du logo (512 × 512),
pour être superposés tels quels. Aucune nouvelle illustration : on ne fait
que (1) extraire l'œil droit d'origine, (2) peindre l'écran de la mascotte
sous cet œil avec son propre dégradé, ajusté sur ses pixels voisins, et
(3) tracer l'œil fermé avec l'encre de la mascotte (couleur de sa pupille).
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

SRC = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)

mark = np.asarray(Image.open(SRC).convert("RGBA")).astype(np.float64)
H, W = mark.shape[:2]
assert (W, H) == (512, 512), "repère attendu : 512 × 512"

# Œil droit (côté droit de l'image), mesuré sur le logo : bornes 298–344 ×
# 232–287, donc centre (321, 259.5) et demi-axes 23.5 × 28.
CX, CY, RX, RY = 321.0, 259.5, 23.5, 28.0
SS = 4  # suréchantillonnage pour des bords lissés


def ellipse_coverage(cx, cy, rx, ry, feather):
    """Couverture 0..1 d'une ellipse, bord adouci sur `feather` pixels."""
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    acc = np.zeros((H, W))
    for oy in range(SS):
        for ox in range(SS):
            px = xs + (ox + 0.5) / SS
            py = ys + (oy + 0.5) / SS
            d = np.sqrt(((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2)
            # distance radiale approximative en pixels depuis le bord
            edge = (1.0 - d) * min(rx, ry)
            acc += np.clip(edge / feather + 0.5, 0, 1)
    return acc / (SS * SS)


rgb = mark[..., :3]
alpha = mark[..., 3] / 255.0
lum = rgb @ np.array([0.299, 0.587, 0.114])

# --- 1. Œil d'origine seul --------------------------------------------------
eye_mask = ellipse_coverage(CX, CY, RX + 0.6, RY + 0.6, 1.2)
eye = np.dstack([rgb, alpha * eye_mask * 255.0])
Image.fromarray(eye.round().clip(0, 255).astype(np.uint8), "RGBA").save(
    OUT / "mark-eye-right.png", optimize=False)

# --- 2. Écran sous l'œil ----------------------------------------------------
# Ajustement linéaire couleur = a + b·x + c·y sur un anneau de pixels d'écran
# autour de l'œil (sans sourcil, joue, reflet ni contour).
ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
d = np.sqrt(((xs - CX) / RX) ** 2 + ((ys - CY) / RY) ** 2)
screen = (alpha > 0.99) & (d > 1.25) & (d < 2.1) & (lum > 150) \
    & (rgb[..., 1] > rgb[..., 0] + 25) & (rgb[..., 1] > 170)
X = np.column_stack([np.ones(screen.sum()), xs[screen], ys[screen]])
coef, *_ = np.linalg.lstsq(X, rgb[screen], rcond=None)
fit = coef[0] + coef[1] * xs[..., None] + coef[2] * ys[..., None]
residual = np.abs(X @ coef - rgb[screen]).mean(axis=0)
print("pixels d'écran ajustés :", int(screen.sum()), "écart moyen RVB :", residual.round(2))

cover_mask = ellipse_coverage(CX, CY, RX + 2.2, RY + 2.2, 1.4)
# Ne jamais repeindre le sourcil : l'encre (pixels sombres) reste visible.
ink = np.clip((120.0 - lum) / 60.0, 0, 1) * (ys < CY - RY + 1.5)
cover_alpha = cover_mask * (1.0 - ink)
cover = np.dstack([fit, cover_alpha * 255.0])
Image.fromarray(cover.round().clip(0, 255).astype(np.uint8), "RGBA").save(
    OUT / "mark-eye-cover.png", optimize=False)

# --- 3. Œil fermé (arc souriant) ---------------------------------------------
# Encre = couleur mesurée au centre de la pupille d'origine.
ink_rgb = mark[262, 323, :3]
print("encre de la mascotte :", ink_rgb.astype(int))
# Arc « ‿ » : quadratique de (CX-17, CY+1) à (CX+17, CY+1), creux à CY+13.
x0, x1, y_end, y_mid = CX - 17.0, CX + 17.0, CY + 1.0, CY + 13.0
half_width = 3.1  # trait ~6 px dans le repère 512
big = np.zeros((H * SS, W * SS))
ts = np.linspace(0, 1, 400)
px = (1 - ts) ** 2 * x0 + 2 * (1 - ts) * ts * CX + ts ** 2 * x1
py = (1 - ts) ** 2 * y_end + 2 * (1 - ts) * ts * (2 * y_mid - y_end) + ts ** 2 * y_end
gy, gx = np.mgrid[0:H * SS, 0:W * SS].astype(np.float64)
gx = (gx + 0.5) / SS
gy = (gy + 0.5) / SS
box = (gx > x0 - 6) & (gx < x1 + 6) & (gy > y_end - 6) & (gy < y_mid + 6)
dist = np.full(gx.shape, 99.0)
for x, y in zip(px, py):
    dd = np.hypot(gx[box] - x, gy[box] - y)
    dist[box] = np.minimum(dist[box], dd)
big = np.clip(half_width - dist + 0.5, 0, 1)
arc_alpha = big.reshape(H, SS, W, SS).mean(axis=(1, 3))
closed = np.dstack([np.broadcast_to(ink_rgb, (H, W, 3)), arc_alpha * 255.0])
Image.fromarray(closed.round().clip(0, 255).astype(np.uint8), "RGBA").save(
    OUT / "mark-eye-closed.png", optimize=False)
print("calques écrits dans", OUT)
