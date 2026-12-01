"""Count diagnostic signatures from the disposable AVD without publishing raw Android logs."""
import collections
import json
import re
import subprocess
import sys
from pathlib import Path

pkg="com.sevenmotion.tv.seven_tv"
pid=subprocess.run(["adb","shell","pidof",pkg],capture_output=True,timeout=10).stdout.decode().strip().split()
log=subprocess.run(["adb","logcat","-d",*(["--pid",pid[0]] if pid else [])],capture_output=True,timeout=30).stdout.decode(errors="replace") if pid else ""
patterns=["UnknownHostException","ConnectException","SocketTimeoutException","Cleartext HTTP traffic","Connection refused",
          "MediaCodecVideoRenderer","MediaCodecRenderer","DecoderInitializationException","ExoPlaybackException",
          "InvalidResponseCodeException","UnrecognizedInputFormatException","BehindLiveWindowException",
          "ERROR_CODE_IO_NETWORK_CONNECTION_FAILED","ERROR_CODE_PARSING_CONTAINER_UNSUPPORTED","OutOfMemoryError",
          "MediaCodecVideoDecoderException","FATAL EXCEPTION"]
data={p:len(re.findall(re.escape(p),log,re.I)) for p in patterns}
data["app_process_found"]=bool(pid)
Path(sys.argv[1]).write_text(json.dumps(data,indent=2))
