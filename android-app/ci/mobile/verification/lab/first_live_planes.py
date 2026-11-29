"""Retain optical evidence for a synthetic stream while keeping private UI out of artifacts."""
import re
import time
from pathlib import Path
from xml.etree.ElementTree import ParseError
from PIL import Image
from catalog_view import caption
from decoder_gap import decoded
from labui import PACKAGE, adb, tree

def call(fn, default):
    try:
        return fn()
    except (OSError,ValueError,RuntimeError,TimeoutError,ParseError):
        return default
    except __import__('subprocess').SubprocessError:
        return default

def focus():
    def focused():
        # Full window dump contains the focus fields on API 35; the narrower
        # 'dumpsys window windows' command misses these on this system image.
        entry={}
        for family,cmd,fields in (
            ("window",["dumpsys","window"],["mCurrentFocus","mFocusedApp"]),
            ("activity",["dumpsys","activity","activities"],["topResumedActivity","mResumedActivity","ResumedActivity"])):
            data=adb("shell",*cmd,timeout=5)
            for field in fields:
                row=next((s for s in data.splitlines() if re.search(r'\b'+field+r'[=:\s]',s)),None)
                if row is None: continue
                target=re.search(r'([a-zA-Z][\w.]+/[\.\w$]+)',row)
                # Preserve only component names, never the tag or window title.
                entry[family+"_"+field]=target[1] if target else None
        return entry
    return call(focused,{})

def visible_state():
    def read():
        ui=tree()
        keys=set()
        for node in ui.iter('node'):
            for text in caption(node).splitlines():
                text=text.strip()
                if re.fullmatch(r'lab\d{5}[ab]|LABGROUP\d{3}|REC|play|lecture|pause|stop|tracks|pistes|audio|screen|retry|try again|reconnecting|chargement|loading|continuer|continue|got it|cellular data|donn.es mobiles',text,re.I):
                    keys.add(text)
        return dict(nodes=sum(1 for _ in ui.iter('node')),labels=sorted(keys))
    return call(read,{})

def more_events(pid,clock,begin,end):
    if 'epoch' not in clock: return []
    def read():
        data=adb('logcat','-d','-v','epoch','--pid='+pid,'-s','SevenMotionFeed:V','ExoPlayerImpl:V','MediaCodec:V','CCodec:V','MediaCodecVideoRenderer:V','ExoPlayerImplInternal:V','SurfaceUtils:V',timeout=12)
        found=[]
        for line in data.splitlines():
            m=re.match(r'^\s*(\d+\.\d+)',line)
            if not m: continue
            ts=float(m[1])+clock['epoch']['offset']
            if ts<begin-.1 or ts>end+.5: continue
            patterns=(('explicit-first-frame',r'onRenderedFirstFrame|firstFrameAfterSwipeMs|renderedFirstFrame'),
                      ('codec-error',r'CodecException|DecoderInitializationException|PlaybackException|playback error'),
                      ('output-format',r'output format changed|output format has changed|onOutputFormatChanged'),
                      ('renderer-enable',r'onVideoEnabled|decoderInitialized'),
                      ('codec-start',r'\bstart complete|start\(\)'),
                      ('surface-connect',r'connectToSurface|connecting to surface'),
                      ('surface-disconnect',r'disconnecting from surface'),
                      ('media3-init',r'ExoPlayerImpl\s*:\s*Init\b'),
                      ('media3-release',r'ExoPlayerImpl\s*:\s*Release\b'))
            for kind,pattern in patterns:
                if re.search(pattern,line,re.I):
                    found.append(dict(event=kind,ms=round((ts-begin)*1000))); break
        return found
    return call(read,[])

class TrialFrames:
    def __init__(self):
        self.samples={'adb':[],'console':[]}

    def keep(self, plane, image):
        stamp=time.monotonic()
        samples=self.samples[plane]
        if samples and stamp-samples[-1][0] < .55: return
        if len(samples)>=90: return
        view=image.convert('RGB')
        view.thumbnail((680,680))
        samples.append((stamp, view))

    def diagnose(self,out,attempt,start):
        observations={}
        for plane, samples in self.samples.items():
            records=[]
            for t,im in samples:
                row=decoded(im)
                row['ms']=round((t-start)*1000); records.append(row)
            # Tiny center colour cells preserve the broad veil or moving test
            # pattern. No readable text, system bars, source URLs or IDs.
            if samples:
                for index in sorted(set((0,len(samples)//2,len(samples)-1))):
                    _,im=samples[index]; w,h=im.size
                    strip=im.crop((w//4, h*3//8, w*3//4, h*5//8)).resize((32,12),Image.Resampling.BOX)
                    base=Path(out)/f"centre-{attempt}-{plane}-{index}"
                    strip.resize((320,120),Image.Resampling.NEAREST).save(str(base)+'.png')
                    strip.point([min(255,i*8) for i in range(256)]*3).resize((320,120),Image.Resampling.NEAREST).save(str(base)+'-gain8.png')
            observations[plane]=records
        return observations
