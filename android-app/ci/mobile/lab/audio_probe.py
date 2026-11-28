"""Witness digital audio at the emulator's PulseAudio sink with host timestamps."""
import array
import collections
import math
import shutil
import subprocess
import threading
import time


class AudioProbe:
    def __init__(self):
        self.process = None
        self.events = collections.deque(maxlen=1500)
        self.thread = None

    def __enter__(self):
        if shutil.which('parec'):
            self.process = subprocess.Popen(
                ['parec','--device=seven_lab.monitor','--raw','--format=s16le',
                 '--channels=1','--rate=16000','--latency-msec=20'],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.thread = threading.Thread(target=self.read, daemon=True)
            self.thread.start()
        return self

    @staticmethod
    def classify(block):
        samples = array.array('h', block)
        if not samples or max(samples)-min(samples)<90:
            return None
        powers = []
        for frequency in (440,880):
            coefficient = 2*math.cos(2*math.pi*frequency/16000)
            a = b = 0.0
            for sample in samples:
                a, b = sample + coefficient*a-b, a
            powers.append(a*a+b*b-coefficient*a*b)
        strongest = max(powers)
        total = sum(x*x for x in samples)*len(samples)
        if strongest < total*.23 or strongest < 7*min(powers):
            return None
        return 'AB'[powers.index(strongest)]

    def read(self):
        while True:
            buf = self.process.stdout.read(640)
            if len(buf) != 640:
                return
            end = time.monotonic()
            self.events.append((end,self.classify(buf)))

    def first(self, target, start):
        previous = None
        for end, channel in self.events.copy():
            if end >= start and channel==previous==target:
                return round(1000*(end-start))
            previous = channel if end >= start else None
        return None

    def __exit__(self, *_):
        if self.process:
            self.process.terminate()
            self.process.wait(timeout=4)
            self.thread.join(timeout=2)
