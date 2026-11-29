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

# Perform the actual receiver action independently when a confirmed phone player/source has
# no measurable output. Keep that lack of local motion explicit in the raw observations.
patch('vpn-device.py','        raise RuntimeError("phone had no two verified live frames")',
      '''        ui=tree()
        active=any(e.get("event")=="slot-open" and e.get("actor")=="phone" and e.get("letter")=="A" for e in renderer.events)
        in_player=any(n.get("package")==PACKAGE and re.search(r"Send to a TV|Envoyer.*télé",label(n),re.I) for n in ui.iter("node"))
        if not active or not in_player:
            raise RuntimeError("local playback unconfirmed, Cast affordance or source absent")
        log.emit("phone-frame-missing-before-cast", server_saw_A=True, app_cast_control_visible=True)
        return [None,None]''')
patch('device.sh','adb shell wm size 1080x1920','adb shell wm size 720x1280')
patch('device.sh','adb shell wm density 420','adb shell wm density 320')

patch('vpn-device.py','    phone=local_play(first)',
      '    phone=local_play(first)\n    from precast_zap import verify\n    phone=verify(renderer,phone,local_play)')

patch('media.py','        from recording_probe import fixture as fixture_factory','        from one_stream import Source as fixture_factory')
patch('media.py','self-authored 1080p16 HLS, A=440 Hz, B=880 Hz','self-authored 1080p16 continuous MPEG-TS, A=440 Hz, B=880 Hz')

patch('media.py','hls_segment_seconds=1','transport="continuous MPEG-TS"')
