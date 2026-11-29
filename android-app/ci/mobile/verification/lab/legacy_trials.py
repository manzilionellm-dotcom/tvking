import collections,hashlib,io,json,math,pathlib,re,subprocess,sys,threading,time
from PIL import Image
from decoder_gap import decoded,clocks,native_events,surfaces,safe
from frame_motion import forward
from native_surface_control import android_state,run_native,layer_probe,route_labels
from labui import adb,PACKAGE
from media_fixture import BASE,witness
now=time.monotonic
def inspect_audio(clip,start,stop):
 args=['ffmpeg','-v','error','-nostdin','-i',str(clip),'-vn','-ac','1','-ar','16000','-f','s16le','pipe:1']
 from audio_probe import AudioProbe
 out=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30)
 pcm=out.stdout
 first={};prev=None;counts=collections.Counter();window=[]
 for i in range(0,len(pcm)-639,640):
  t=i/32000
  tone=AudioProbe.classify(pcm[i:i+640])
  if t<start or t>stop:continue
  if tone==prev and tone in ('A','B'):
   first.setdefault(tone,t);counts[tone]+=1
  prev=tone
 return dict(stream_decoded=out.returncode==0,audio_s=len(pcm)/32000,first_pairs_recording_s=first,tone_pairs=counts)
def probes(stop,bag):
 while not stop.is_set():
  for ch in 'AB':
   t=now()
   try:
    raw=subprocess.check_output(['ffmpeg','-v','error','-nostdin','-threads','1','-user_agent','Independent7Motion','-i',BASE+'/'+ch+'/live.m3u8','-frames:v','1','-threads','1','-f','image2pipe','-c:v','png','pipe:1'],timeout=8,stderr=subprocess.DEVNULL)
    m=witness(raw)
   except (OSError,subprocess.SubprocessError):m=None
   bag.append(dict(ch=ch,t=now(),marker=m,duration_s=round(now()-t,3)))
  stop.wait(3)
def guest_image(out):
 try:
  t=now();raw=subprocess.check_output(['adb','exec-out','screencap','-p'],timeout=15)
  im=Image.open(io.BytesIO(raw));im.save(out);return dict(begin=t,end=now(),mark=decoded(im))
 except (OSError,subprocess.SubprocessError,ValueError):return None
def case(mode,open_player,frame,fixture,sound,emit,out):
 fixture.legacy_mode=mode
 adb('shell','settings','put','system','accelerometer_rotation','0');adb('shell','settings','put','system','user_rotation','0')
 open_player();pid=adb('shell','pidof',PACKAGE).strip()
 if not pid.isdigit():raise RuntimeError('7 MOTION process unavailable')
 b=frame();dims=b.size
 if dims!=(480,720):raise RuntimeError('480x720 local-reference viewport unavailable')
 bag=[];signals=[];stop=threading.Event();watch=threading.Thread(target=probes,args=(stop,bag),daemon=True);watch.start()
 clip=out/(mode+'-output.webm');record0=now();post_t=0;max_end=0
 console=lambda *args:adb('emu','screenrecord',*args,timeout=10)
 try:
  result=console('start','--size','240x360','--fps','8','--time-limit','160',str(clip));record1=now()
  if 'KO' in result:raise RuntimeError('emulator AV recorder unavailable')
  def observe(phase,seconds):
   begin=now();last=None;latest=None;first={};moving={};black=0;counts=collections.Counter();most=collections.Counter();n=0
   while now()-begin<seconds:
    try:
     s=now();im=frame();t=now();levels=decoded(im);mark=levels['visible'];dim=levels['dim']
     n+=1;ch=mark[0] if mark else '?';counts[ch]+=1
     if levels['black16_pct']>=95:black+=1
     thumb=im.convert('RGB');thumb.thumbnail((240,360));h=hashlib.blake2b(thumb.tobytes(),digest_size=8).hexdigest();most[h]+=1
     if n==1 or n%25==0 or mark and ch not in first:thumb.save(out/f'{mode}-{phase}-{n}.png')
     signals.append(dict(phase=phase,t=t,elapsed_s=t-begin,capture_ms=round(1000*(t-s)),marker=mark,dim=dim,dark16=levels['black16_pct'],hash=h))
     if mark:
      first.setdefault(ch,[t,mark[1]])
      if latest and forward(latest[1],mark,t-latest[0]):moving.setdefault(ch,[t,latest[1][1],mark[1]])
     latest=(t,mark) if mark else None
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):counts['missing']+=1
    time.sleep(.09)
   emit('api25-phase',mode=mode,phase=phase,started_s=begin,finished_s=now(),samples=n,counts=counts,first=first,first_consecutive_advance=moving,mostly_black_samples=black,frequent_composed_hashes=most.most_common(3),tones=sound.since(begin))
  emit('route-before-swipe',mode=mode,labels=safe(route_labels,[]))
  observe('pre',5)
  c=safe(clocks,{});network=len(fixture.events);post_t=now();coords=[240,547,240,201]
  adb('shell','input','touchscreen','swipe',*map(str,coords),'170',timeout=12);release=now()
  emit('api25-input',mode=mode,gesture='48pct 170ms',coords=coords,host_before=post_t,host_after=release,command_queue_bound_ms=round(1000*(release-post_t)),record_command_bounds=[record0,record1],clocks=c)
  def mid_sample():
   time.sleep(8)
   emit('app-surface-during-playback',mode=mode,host_time=now(),state=android_state(PACKAGE))
   try:layer_probe(PACKAGE,'app-before-tap',out,emit)
   except Exception as err:emit('layer-probe-error',phase='app-before-tap',detail=str(err)[:300])
  mid=threading.Thread(target=mid_sample,daemon=True);mid.start()
  observe('post-swipe',75)
  mid.join(40)
  second=now();g1=guest_image(out/(mode+'-pre-neutral-android.png'))
  adb('shell','input','tap','240','360');emit('route-after-centre',labels=safe(route_labels,[]))
  try:layer_probe(PACKAGE,'app-after-centre',out,emit)
  except Exception as err:emit('layer-probe-error',phase='app-after-centre',detail=str(err)[:300])
  observe('neutral-tap',10);g2=guest_image(out/(mode+'-post-neutral-android.png'))
  adb('shell','settings','put','system','user_rotation','1')
  adb('emu','sensor','set','acceleration','9.78:0:0.81');observe('rotation',10)
  max_end=now()
  emit('api25-trace',mode=mode,pid=pid,neutral_host_s=second,guest_before=g1,guest_after=g2,peer_frames=bag,signals=signals,media3=safe(lambda:native_events(pid,c,post_t,max_end)),surfaces=safe(lambda:surfaces(c,post_t,max_end)),source=[dict(ch=e['source'],resource=e.get('resource'),status=e['status'],at=e['t'],end=e['end']) for e in fixture.events[network:] if not e['independent'] and e['source']in 'AB'],end_s=max_end)
 finally:
  safe(lambda:console('stop'));stop.set();watch.join(9)
  if post_t and clip.exists():
   audio=safe(lambda:inspect_audio(clip,max(0,post_t-record1),max_end-record0),{})
   emit('api25-native-av',mode=mode,sha256=hashlib.sha256(clip.read_bytes()).hexdigest(),size=clip.stat().st_size,audio=audio)
def run(open_player,frame,fixture,sound,emit):
 out=pathlib.Path(sys.argv[2]);success=0
 for mode in ('continuous',):
  try:case(mode,open_player,frame,fixture,sound,emit,out);success+=1
  except Exception as ex:
   emit('api25-case-failure',mode=mode,error=type(ex).__name__,detail=str(ex)[:145])
 try:
  adb('shell','input','keyevent','4');time.sleep(1);emit('route-after-back',labels=safe(route_labels,[]))
 except Exception as ex:emit('route-back-error',error=type(ex).__name__)
 try:run_native(fixture,frame,emit,out)
 except Exception as ex:emit('platform-control-failure',error=type(ex).__name__,detail=str(ex)[:200])
 if not success:raise RuntimeError('no source completed the diagnostic')
