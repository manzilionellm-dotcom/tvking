"""Verify marked audio and video at independent positions of delivered MediaStore files."""
import array
import contextlib
import io
import math
import statistics
import subprocess
from unittest.mock import patch

from PIL import Image
from media_fixture import Fixture, make_clip, witness


def marked_clip(directory, letter):
    clip = make_clip(directory,letter)
    staged = directory/f"{letter}-clock.mp4"
    # Each whole second starts with quieter audio. Marker 8,16*(k)+8 is the rising edge.
    subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(clip),"-map","0:v:0","-map","0:a:0",
                    "-c:v","copy","-af","volume='0.12+0.88*gte(mod(t,1),0.5)':eval=frame",
                    "-c:a","aac","-b:a","128k","-movflags","+faststart","-y",str(staged)],check=True)
    staged.replace(clip)
    return clip


@contextlib.contextmanager
def fixture(directory):
    # This override changes only the A/B content generator in this host test process.
    with patch("media_fixture.make_clip", marked_clip), Fixture(directory) as local:
        yield local


def audiovisual(path, seek):
    # Both decodes use the same requested media clock, kept to an integer number of picture frames.
    at=round(seek*16)/16
    picture_args = ["ffmpeg","-nostdin","-v","error","-ss",str(at),"-i",str(path),"-map","0:v:0",
                    "-t","2","-vf","scale=512:288","-pix_fmt","rgb24","-threads","1","-f","rawvideo","pipe:1"]
    sound_args = ["ffmpeg","-nostdin","-v","error","-ss",str(at),"-i",str(path),"-map","0:a:0",
                  "-t","2","-ac","1","-ar","16000","-f","s16le","pipe:1"]
    frames=subprocess.check_output(picture_args,timeout=35)
    samples=array.array("h",subprocess.check_output(sound_args,timeout=35))
    frame_bytes=512*288*3
    # Use the very same optical scale and bit decoder as on the phone's screencap.
    decoded=[]
    for i in range(len(frames)//frame_bytes):
        image=Image.frombytes("RGB",(512,288),frames[i*frame_bytes:(i+1)*frame_bytes])
        b=io.BytesIO();image.save(b,format="PNG")
        decoded.append(witness(b.getvalue()))
    video_edges=[i/16 for i in range(1,len(decoded)) if decoded[i] and decoded[i-1]
                 and decoded[i][0]==decoded[i-1][0] and decoded[i][1]%16>=8>decoded[i-1][1]%16]
    block=320  # 20 ms
    energies=[]
    for i in range(0,len(samples)-block+1,block):
        energies.append(math.sqrt(sum(v*v for v in samples[i:i+block])/block))
    if not video_edges or not energies:return {"media_s":at,"measured":False}
    sorted_energy=sorted(energies)
    low=sorted_energy[len(energies)//5];high=sorted_energy[(len(energies)*4)//5]
    if high<3*max(low,1):return {"media_s":at,"measured":False}
    threshold=(low+high)/2
    audio_edges=[i*.020 for i in range(1,len(energies)) if energies[i]>=threshold>energies[i-1]]
    paired=[min(audio_edges,key=lambda edge: abs(edge-v))-v for v in video_edges] if audio_edges else []
    paired=[offset for offset in paired if abs(offset)<.48]
    return dict(media_s=at,measured=bool(paired),audio_minus_picture_ms=[round(d*1000) for d in paired],
                picture_sample_interval_ms=62.5,audio_sample_interval_ms=20)


def checkpoints(path, seconds):
    if seconds<3:return []
    return [audiovisual(path, t) for t in sorted({1.,max(1.,seconds/2-1),max(1.,seconds-2.5)})]
