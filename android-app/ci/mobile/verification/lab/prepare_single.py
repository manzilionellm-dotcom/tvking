from pathlib import Path
root=Path(__file__).resolve().parent
def patch(path,old,new):
    p=root/path
    txt=p.read_text()
    if txt.count(old)!=1:raise ValueError('unmatched QA recipe '+path+' '+old[:25])
    p.write_text(txt.replace(old,new))
patch('media.py','adb("install","-r",str(apk),timeout=120); isolate_app()','isolate_app()')
patch('media.py','from audio_probe import AudioProbe','from android_sound import AndroidSound as AudioProbe')
patch('media.py','def recordings():','def recordings():\n    import single_rec\n    return single_rec.run(globals())')
patch('vpn-device.py','log.emit("file",sha256=prepare_apk(apk))','from installed_apk import installed_digest\n    import hashlib\n    digest=hashlib.sha256(apk.read_bytes()).hexdigest()\n    assert installed_digest(PACKAGE,digest,apk.stat().st_size)==digest\n    log.emit("file",sha256=digest)')
patch('vpn-device.py','cast_fixture_phone(BASE+"/catalog.m3u",first)','cast_fixture_phone(BASE+"/catalog.m3u",False)')
patch('vpn-device.py','enumerate(("off","allow"))','enumerate(("off",))')
p=root/'device.sh';txt=p.read_text();pivot='export SEVEN_ACCESSIBILITY=1\n'
assert txt.count(pivot)==1
p.write_text(txt.split(pivot)[0]+pivot+'bash "$lab/one_session.sh" "$candidate" "$out"\n')

# Both companion installations use one ephemeral key, including after device reboot.
patch('../driver/start.sh','keytool -genkeypair','[[ -f "$work/key" ]] || keytool -genkeypair')
patch('../driver/start.sh','adb install "$work/driver.apk"','adb install -r "$work/driver.apk"')

# Allow ordinary unconstrained requests only on the local, pre-Cast transport-stream check.
# The independent receiver uses the existing strict one-connection default.
patch('cast_renderer.py','if owner.active:',"if owner.active and not getattr(owner,'allow_parallel_reads',False):")
# The earlier TS witness creates the same two controlled rows, with their original HLS
# URLs restored before the recording. Avoid re-seeding a nonempty installation.
patch('seeded_video.py','    adb("shell","/data/local/tmp/seven-seed-video",db,str(count))',
      '    if adb("shell","/data/local/tmp/seven-catalog-read",db).strip()!="2,2":\n        adb("shell","/data/local/tmp/seven-seed-video",db,str(count))')
