# Reconstruct the verified unsigned AAB from its original 25 GitHub parts.
import base64, hashlib, io, json, struct, sys
from pathlib import Path
from zipfile import ZipFile
OLD = 'tv-emotion-play-1797857955'
BASE_SHA = '553cd65d12b72567eb2fcab8ccd9dd5e5b40d8713b945381ab7fcb7b1282c278'
TARGET_SHA = '8d219d8703789cfd94cc8c22b800ec136e2fe58766dfabfe075e01d04e2ebf42'

def records(raw):
    """Yield raw ZIP local records without descriptors, and matching directory records."""
    with ZipFile(io.BytesIO(raw)) as archive:
        pos = archive.start_dir
        for info in archive.infolist():
            start = info.header_offset
            if raw[start:start + 4] != b"PK\x03\x04" or raw[pos:pos + 4] != b"PK\x01\x02":
                raise ValueError("Malformed base ZIP")
            end = start + 30 + sum(struct.unpack_from("<HH", raw, start + 26)) + info.compress_size
            next_pos = pos + 46 + sum(struct.unpack_from("<HHH", raw, pos + 28))
            yield info.filename, raw[start:end], raw[pos:next_pos]
            pos = next_pos

def normalized(record, offset):
    """Use the original deflated bytes and reconstruct the new seekable ZIP headers."""
    name, body, directory = record
    header = bytearray(body[:30])
    entry = bytearray(directory)
    flags = 0 if name.isascii() else 0x800
    struct.pack_into("<H", header, 6, flags)
    struct.pack_into("<H", entry, 8, flags)
    header[14:26] = entry[16:28]  # CRC, compressed size and uncompressed size.
    if entry[38:42] == bytes(4):
        struct.pack_into("<I", entry, 38, 0o600 << 16)
    struct.pack_into("<I", entry, 42, offset)
    return bytes(header) + body[30:], bytes(entry)

def restore():
    data = bytearray()
    for i in range(25):
        data.extend((Path(OLD) / f"part-{i:04d}").read_bytes())
    if hashlib.sha256(data).hexdigest() != BASE_SHA:
        raise ValueError("Incorrect original bundle")
    delta = json.loads(Path(__file__).with_name("delta.json").read_bytes())
    changes = delta["records"]

    def decode(text):
        return base64.b64decode(text, validate=True)

    def replacement(i):
        local, central = changes.pop(str(i))
        return decode(local), decode(central)

    directory = bytearray()
    with Path(sys.argv[1]).open("xb") as out:
        for i, record in enumerate(records(data)):
            if str(i) in changes:
                local, central = replacement(i)
            else:
                local, central = normalized(record, out.tell())
            out.write(local)
            directory.extend(central)
        local, central = replacement(i + 1)  # Final classes3.dex entry.
        if changes:
            raise ValueError("Unexpected patch record")
        out.write(local)
        directory.extend(central)
        out.write(directory)
        out.write(decode(delta["end"]))
    with Path(sys.argv[1]).open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != TARGET_SHA:
        raise ValueError("Reconstructed AAB mismatch")

if __name__ == "__main__":
    restore()
