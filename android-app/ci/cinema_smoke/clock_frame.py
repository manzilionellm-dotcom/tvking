"""Embed and independently read seven binary clock bits in a synthetic video."""
import sys
from pathlib import Path

from PIL import Image


def filter_expression():
    # Place the frame clock in the middle of the picture, clear of the controls.
    cells = ['drawbox=x=88:y=78:w=144:h=24:c=black:t=fill']
    cells.append('drawbox=x=88:y=78:w=16:h=24:c=magenta:t=fill')
    for bit in range(7):
        cells.append(f"drawbox=x={104 + 16 * bit}:y=78:w=16:h=24:c=white:t=fill:enable='bitand(floor(t),{1 << bit})'")
    cells.append('drawbox=x=216:y=78:w=16:h=24:c=cyan:t=fill')
    return ','.join(cells)


def clock(frame: Path):
    pic = Image.open(frame).convert('RGB')
    width, height = pic.size
    pixels = pic.load()

    def runs(y, predicate):
        start = None
        found = []
        for x in range(width // 8, 7 * width // 8):
            if predicate(*pixels[x, y]):
                if start is None:
                    start = x
            elif start is not None:
                if x - start >= 8:
                    found.append((start, x))
                start = None
        return found

    for y in range(height // 2, 2 * height // 3, max(1, height // 150)):
        left = runs(y, lambda r, g, b: min(r, b) - g > 95)
        right = runs(y, lambda r, g, b: min(g, b) - r > 95)
        for a, b in left:
            for c, d in right:
                cell = ((c + d) - (a + b)) / 16
                if cell < 5 or any(not .62 * cell < v < 1.4 * cell for v in [b - a, d - c]):
                    continue
                first_mid = (a + b) / 2
                rgb = [pixels[round(first_mid + cell * i), y] for i in range(1, 8)]
                if not all(max(v) - min(v) < 35 and (max(v) < 90 or min(v) > 145) for v in rgb):
                    continue
                return sum((1 << bit) for bit, v in enumerate(rgb) if min(v) > 145)
    raise ValueError('No visible seven-bit film clock in the screenshot')


if __name__ == '__main__':
    print(filter_expression() if len(sys.argv) == 1 else clock(Path(sys.argv[1])))
