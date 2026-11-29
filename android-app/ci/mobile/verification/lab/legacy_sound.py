import json,math,os,struct,subprocess,time
from audio_probe import AudioProbe
class LegacySound(AudioProbe):
 def __enter__(self):
  self.cal=False;self.apps=[]
  super().__enter__()
  before=time.monotonic()
  block=b''.join(struct.pack('<h',int(6400*math.sin(i*2*math.pi*440/16000)))for i in range(8000))
  try:
   subprocess.run(['pacat','--device=seven_lab','--raw','--format=s16le','--channels=1','--rate=16000'],input=block,timeout=5,check=True)
   end=time.monotonic()+2
   while time.monotonic()<end and self.first('A',before) is None:time.sleep(.08)
   self.cal=self.first('A',before) is not None
   inputs=json.loads(subprocess.check_output(['pactl','--format=json','list','sink-inputs'],timeout=5))
   for i in inputs:
    p=i.get('properties',{});self.apps.append(p.get('application.name')or p.get('application.process.binary','unknown'))
  except (OSError,subprocess.SubprocessError,ValueError):pass
  time.sleep(.25);self.events.clear();return self
 def since(self,start):return {k:sum(t>=start and v==k for t,v in self.events.copy()) for k in 'AB'}
 def status(self):
  return dict(host_tone_calibrated=self.cal,active_pulse_clients=self.apps,method='Google SDK API 25 emulator direct Pulse output; console AV recording acquired independently')
