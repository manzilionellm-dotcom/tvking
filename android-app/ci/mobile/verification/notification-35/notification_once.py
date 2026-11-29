"""Observe the Android POST_NOTIFICATIONS prompt for the test app, then allow it once."""
import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET


def permission_record(out, package, component, launch, capture, words):
    def shell(*args):
        result=subprocess.run(['adb','shell',*args],text=True,capture_output=True,timeout=10)
        return result.stdout if result.returncode==0 else ''
    def granted():
        line=re.search(r'android\.permission\.POST_NOTIFICATIONS:\s*granted=(true|false)',shell('dumpsys','package',package))
        return line[1]=='true' if line else None
    def focused():
        for text in shell('dumpsys','window').splitlines():
            if 'mCurrentFocus=' in text:
                m=re.search(r'((?:com\.android|com\.google\.android)\.permissioncontroller)/[\w.$]+',text)
                return m[1] if m else None
        return None
    begin=time.monotonic()
    evidence=dict(package=package,permission='android.permission.POST_NOTIFICATIONS',old_value=granted(),choice='unanswered',clicked=False)
    def save():
        (out/'notification-choice.json').write_text(json.dumps(evidence,indent=2)+'\n')
    assert package=='com.manzilionellm.tvking.lab'
    save()
    launch(component)
    deadline=time.monotonic()+75
    while time.monotonic()<deadline:
        try: focus=focused()
        except subprocess.SubprocessError: focus=None
        if not focus:
            time.sleep(.4);continue
        # Require the system permission activity, the complete question for this
        # application's notification permission, and its unique Allow button.
        tree=None
        try:
            result=shell('uiautomator','dump','/data/local/tmp/lab-notification.xml')
            if 'dump' in result.lower():tree=ET.fromstring(shell('cat','/data/local/tmp/lab-notification.xml'))
        except (ET.ParseError,subprocess.SubprocessError): pass
        img=capture()
        if img is None:continue
        text='';target=None
        if tree is not None:
            nodes=[n for n in tree.iter('node') if n.get('package')==focus]
            text=' '.join(n.get('text','') for n in nodes)
            btn=[n for n in nodes if n.get('resource-id','').endswith(':id/permission_allow_button') and n.get('text','').casefold() in ('allow','autoriser')]
            if len(btn)==1:
                bounds=[int(v) for v in re.findall(r'\d+',btn[0].get('bounds',''))]
                if len(bounds)==4:target=((bounds[0]+bounds[2])//2,(bounds[1]+bounds[3])//2,'system resource')
        def correct_question(s):
            norm=' '.join(re.sub(r'[^\w ]',' ',s.casefold()).split())
            return bool(re.search(r'allow 7 motion lab to send (?:you )?notifications|autoriser 7 motion lab [aà] (?:vous )?envoyer des notifications',norm))
        if not correct_question(text) or target is None:
            tokens=words(img)
            text=' '.join(w for w,_,_ in tokens)
            # Allow also appears in the question and Don't allow. Only select
            # an isolated standalone button, verified against its screen line.
            allow=[]
            for w,x,y in tokens:
                near=[word for word,_,ny in tokens if abs(ny-y)<.013]
                if w in ('allow','autoriser') and len(near)==1 and .35<y<.85:
                    allow.append((round(x*img.width),round(y*img.height),'OCR exact label'))
            target=allow[0] if len(allow)==1 else None
        if not correct_question(text) or target is None:continue
        if focused()!=focus:continue
        img.save(out/'notification-first-launch.png')
        evidence.update(question_verified=True,focused_package=focus,control=target[2],elapsed_ms=round(1000*(time.monotonic()-begin)))
        save()
        # A failed injection ends the benchmark. Never click a second time.
        subprocess.run(['adb','shell','input','tap',str(target[0]),str(target[1])],timeout=10,check=True)
        evidence.update(clicked=True,choice='Allow');save()
        until=time.monotonic()+12
        while time.monotonic()<until:
            if granted() is True and focused() is None:break
            time.sleep(.35)
        evidence['new_value']=granted()
        evidence['permission_window_closed']=focused() is None
        save()
        post=capture()
        if post:post.save(out/'notification-after-choice.png')
        if evidence['new_value'] is not True or not evidence['permission_window_closed']:
            raise RuntimeError('Notification choice could not be verified')
        return
    img=capture()
    if img:img.save(out/'notification-first-launch-unconfirmed.png')
    save()
    raise RuntimeError('Exact first-launch notification request not identified')
