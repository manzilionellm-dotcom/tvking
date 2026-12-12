"""Ligne médiane du sourire, de son départ à gauche jusqu'au triangle Lecture.

Sortie : points (repère 512 de mark.png) régulièrement espacés le long de la
ligne, plus le centre et le rayon du triangle. La lueur de l'ouverture suit
ces points ; aucun dessin n'est ajouté au logo.
"""
import json
import sys
from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage
from skimage.morphology import skeletonize

pulse = np.asarray(Image.open(sys.argv[1]).convert('RGBA')).astype(np.float32)[..., 3] / 255
geo = json.loads(Path(sys.argv[2]).read_text())
out = Path(sys.argv[3])

# Travail à 4× pour une ligne médiane lisse.
K = 4
big = np.asarray(Image.fromarray((pulse * 255).astype(np.uint8)).resize((512 * K, 512 * K), Image.BICUBIC)) / 255.0
mask = big > 0.5

# Le triangle : la partie à droite d'une abscisse limite, mesurée sur le logo.
ys, xs = np.where(mask)
x_min, x_max = xs.min(), xs.max()
arrow_cx, arrow_cy = (np.array(geo['arrowCenter512']) * K)
# Le triangle commence là où la ligne cesse d'être un trait fin : on mesure
# l'épaisseur verticale par colonne et on prend la première colonne, depuis
# la droite, où elle redevient celle du trait.
thick = np.array([mask[:, x].sum() for x in range(x_min, x_max + 1)])
stroke = np.median(thick[(thick > 0)][: len(thick) // 2])
xa = x_max
while xa > x_min and thick[xa - x_min] > 1.35 * stroke:
    xa -= 1
tri = mask.copy()
tri[:, :xa] = False
line = mask.copy()
line[:, xa:] = False

skel = skeletonize(line)
pts = np.argwhere(skel)  # (y, x)
# Graphe du squelette (8-voisinage) ; extrémité gauche = départ.
index = {tuple(p): i for i, p in enumerate(pts)}
nbrs = [[] for _ in pts]
for i, (y, x) in enumerate(pts):
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                j = index.get((y + dy, x + dx))
                if j is not None:
                    nbrs[i].append(j)
start = int(np.argmin(pts[:, 1]))
# Plus long chemin depuis le départ (BFS, le squelette est presque un arbre).
prev = {start: None}
dist = {start: 0}
q = deque([start])
while q:
    i = q.popleft()
    for j in nbrs[i]:
        if j not in prev:
            prev[j] = i
            dist[j] = dist[i] + 1
            q.append(j)
# Fin : le point du squelette le plus proche du triangle.
tri_pts = np.argwhere(tri)
tri_c = tri_pts.mean(axis=0)  # (y, x)
end = min(prev.keys(), key=lambda i: (pts[i][0] - tri_c[0]) ** 2 + (pts[i][1] - tri_c[1]) ** 2)
chain = []
i = end
while i is not None:
    chain.append(pts[i])
    i = prev[i]
chain = np.array(chain[::-1], dtype=np.float64)  # du départ vers le triangle
# Lissage léger puis échantillonnage régulier en longueur d'arc.
sm = np.stack([ndimage.gaussian_filter1d(chain[:, k], 6, mode='nearest') for k in (0, 1)], axis=1)
sm = np.vstack([sm, tri_c[None, :]])
seg = np.sqrt(((sm[1:] - sm[:-1]) ** 2).sum(axis=1))
s = np.concatenate([[0], np.cumsum(seg)])
total = s[-1]
N = 64
samples = np.linspace(0, total, N)
ys_ = np.interp(samples, s, sm[:, 0]) / K
xs_ = np.interp(samples, s, sm[:, 1]) / K
points = [[round(float(x), 1), round(float(y), 1)] for x, y in zip(xs_, ys_)]
tri_r = float(np.sqrt(((tri_pts - tri_c) ** 2).sum(axis=1)).max()) / K
result = {
    'points512': points,
    'triangleCenter512': [round(float(tri_c[1] / K), 1), round(float(tri_c[0] / K), 1)],
    'triangleRadius512': round(tri_r, 1),
    'triangleStartX512': round(xa / K, 1),
    'strokeWidth512': round(float(stroke) / K, 1),
}
out.write_text(json.dumps(result, indent=1))
print(json.dumps({k: v for k, v in result.items() if k != 'points512'}), len(points))
print(points[:4], points[-4:])
