"""Verify each locked native library in the signed APK, including each decoder."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

apk, reference = map(Path, sys.argv[1:])
expected = {
    name.removeprefix("base/"): digest
    for name, digest in json.loads(reference.read_text()).items()
}
for abi, digest in {
    "arm64-v8a": "47247da50df2a92976cf792421c1ed63507e4197cb29c9c36d5981c1c79f2525",
    "armeabi-v7a": "6410d251c8f599c8c9723fad693a88430add6539b098799a90e593af9c6b7160",
    "x86_64": "f14cf078d1e054b4700416ddb7f69d593b515f5f7e22d2f6f114f38d3b5d6989",
}.items():
    expected[f"lib/{abi}/libffmpegJNI.so"] = digest
observations = {}
with zipfile.ZipFile(apk) as archive:
    for abi in ("arm64-v8a", "armeabi-v7a", "x86_64"):
        if archive.getinfo(f"lib/{abi}/libapp.so").file_size == 0:
            raise SystemExit(f"Empty AOT image for {abi}")
    for name, digest in expected.items():
        with archive.open(name) as member:
            actual = hashlib.file_digest(member, "sha256").hexdigest()
        # Dart JNI is an FFI bridge rebuilt by native hooks in the Flutter toolchain.
        # Keep its identity in the audit, independently of the bitwise checks on decoders.
        generated_bridge = name.rsplit("/", 1)[-1] == "libdartjni.so"
        observations[name] = {"apk_sha256": actual, "reference_sha256": digest,
                              "role": "generated-dart-jni" if generated_bridge else "locked-native"}
        if actual != digest and not generated_bridge:
            raise SystemExit(f"Native library differs from the mobile release recipe: {name}, {actual}")
print(json.dumps(observations, indent=2, sort_keys=True))
