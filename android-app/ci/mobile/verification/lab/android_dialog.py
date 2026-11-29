"""Recognise the complete Android dialog title and a named recovery action on the visible screen."""
import csv
import io
import re
import subprocess
from itertools import groupby
from PIL import ImageOps


def named_not_responding(image):
    width, height = image.size
    x, y = round(.04 * width), round(.25 * height)
    view = image.crop((x, y, round(.96 * width), round(.78 * height))).convert('RGB')
    w, h = view.size
    # Android 15's standard bright error panel covers the middle of the display.
    pixels = view.resize((48, 48)).getdata()
    if sum(min(rgb) > 205 and max(rgb) - min(rgb) < 40 for rgb in pixels) < 48 * 48 * .15:
        return None
    data = io.BytesIO()
    ImageOps.grayscale(view).save(data, format='PNG')
    p = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '6', 'tsv'], input=data.getvalue(),
                       capture_output=True, timeout=5, check=True)
    words = [v for v in csv.DictReader(io.StringIO(p.stdout.decode(errors='replace')), delimiter='\t')
             if v.get('level') == '5' and v.get('text', '').strip()]
    title = None
    buttons = {}
    for _, segment in groupby(words, lambda v: (v['block_num'], v['par_num'], v['line_num'])):
        line = list(segment)
        sentence = ' '.join(v['text'] for v in line).replace('’', "'")
        match = re.fullmatch(r".*?\b(System UI|Permission controller) isn'?t responding[.!]?", sentence, re.I)
        if match:
            title = match[1].lower()
        if re.search(r'\bClose app\b', sentence, re.I):
            close = next((v for v in line if v['text'].lower() == 'close'), None)
            if close:
                buttons['Close app'] = (x + int(close['left']) + int(close['width'])//2,
                                         y + int(close['top']) + int(close['height'])//2)
    if title is None or 'Close app' not in buttons:
        return None
    return title, buttons['Close app']
