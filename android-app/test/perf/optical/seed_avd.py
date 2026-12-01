"""Populate a disposable rooted AOSP catalogue after recording a failed onboarding probe."""
import os
import sqlite3
import subprocess
import tempfile
from pathlib import Path

def adb(*args, **kw):
    return subprocess.check_output(["adb",*args],timeout=45,**kw)

def seed():
    if not os.environ.get("ANDROID_SERIAL","").startswith("emulator-") or adb("shell","getprop","ro.kernel.qemu").strip()!=b"1":
        raise RuntimeError("seed only an explicitly selected temporary AVD")
    pkg="com.sevenmotion.tv.seven_tv"
    adb("root")
    adb("wait-for-device")
    if adb("shell","id","-u").strip()!=b"0": raise RuntimeError("AVD is not rooted")
    adb("shell","am","force-stop",pkg)
    remote=f"/data/user/0/{pkg}/app_flutter/tv_king.db"
    with tempfile.TemporaryDirectory() as d:
        local=Path(d)/"input.db"
        for suffix in ("","-wal","-shm"):
            if adb("shell",f"test -f {remote+suffix} && echo yes || echo no").strip()==b"yes":
                Path(str(local)+suffix).write_bytes(adb("exec-out","cat",remote+suffix))
        if not local.is_file(): raise RuntimeError("catalogue not initialized")
        replacement=Path(d)/"replace.db"
        with sqlite3.connect(local) as origin,sqlite3.connect(replacement) as dest:
            origin.backup(dest)
            count=dest.execute("select count(*) from channels").fetchone()[0]
            if count:
                print("existing catalogue retained",count,flush=True)
                return
            dest.execute("""insert into playlists(id,name,type,m3u_url,created_at,is_active,channel_count)
                            values(82001,'Optical bench','m3u','http://127.0.0.1:18223/list.m3u',1700000000000,1,4)""")
            for i in range(1,5):
                dest.execute("insert into channels(playlist_id,external_id,name,category,stream_url) values(?,?,?,?,?)",
                             (82001,f"m3u-82001-{i-1}",f"Bench {i:05d} - CH {i:02d}",f"Group {1+(i-1)%2}",
                              f"http://127.0.0.1:18223/media/{i}/live.m3u8"))
            dest.commit()
            dest.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for suffix in ("-wal","-shm"):
            adb("shell",f"test ! -e {remote+suffix} || : > {remote+suffix}")
        adb("shell",f"cat > {remote}",input=replacement.read_bytes())
        print("4 synthetic channels inserted on stopped disposable AVD",flush=True)
