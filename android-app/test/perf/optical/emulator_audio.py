"""Record timestamped digital output from a disposable emulator's authenticated local audio service."""
import argparse
import csv
import os
import time
from pathlib import Path
import grpc
from emulator_controller_pb2 import AudioFormat, AudioPacket


def record(output, duration):
    directories = [Path(os.environ["XDG_RUNTIME_DIR"]) / "avd/running",
                   Path(os.environ["HOME"]) / ".android/avd/running"]
    token = None
    for directory in directories:
        for path in directory.glob("pid_*_info.ini"):
            settings = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
            if settings.get("grpc.port", "").strip() == "8554":
                token = settings.get("grpc.token", "").strip()
    if not token:
        raise RuntimeError("local emulator did not advertise an authenticated audio endpoint")
    output.parent.mkdir(exist_ok=True, parents=True)
    fmt = AudioFormat(samplingRate=16000, channels=AudioFormat.Mono, format=AudioFormat.AUD_FMT_S16)
    with grpc.insecure_channel("127.0.0.1:8554") as channel, output.open("wb") as samples, output.with_suffix(".csv").open("w") as log:
        writer=csv.writer(log)
        writer.writerow(["packet_epoch_us","received_monotonic_ns","first_sample","sample_count"])
        method=channel.unary_stream("/android.emulation.control.EmulatorController/streamAudio",
            request_serializer=AudioFormat.SerializeToString, response_deserializer=AudioPacket.FromString)
        packets=method(fmt, timeout=duration,
            metadata=(("authorization","Bearer "+token),))
        try:
            for packet in packets:
                writer.writerow([packet.timestamp,time.monotonic_ns(),samples.tell()//2,len(packet.audio)//2])
                samples.write(packet.audio)
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.DEADLINE_EXCEEDED:
                raise RuntimeError("emulator audio RPC returned "+error.code().name) from None


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("--duration",type=float,required=True)
    args=parser.parse_args()
    record(args.output,args.duration)
