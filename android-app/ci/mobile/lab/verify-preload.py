"""Check the erased Media3 preload callback in the final, shrunk APK."""
import argparse
import json
import re
import struct
import zipfile

INTERFACE = 'Landroidx/media3/exoplayer/source/preload/TargetPreloadStatusControl;'
METHOD = 'getTargetPreloadStatus'
ABI = '(Ljava/lang/Object;)Ljava/lang/Object;'


class Dex:
    def __init__(self, data):
        self.data = data
        self.strings = []
        for i in range(self.word(56)):
            start = self.word(self.word(60) + 4 * i)
            _, start = self.varint(start)
            end = data.index(0, start)
            self.strings.append(data[start:end].decode('utf-8', 'replace'))
        self.types = [self.strings[self.word(self.word(68) + 4 * i)]
                      for i in range(self.word(64))]

    def word(self, offset):
        return struct.unpack_from('<I', self.data, offset)[0]

    def varint(self, offset):
        value = 0
        for shift in range(0, 35, 7):
            byte = self.data[offset]
            offset += 1
            value |= (byte & 127) << shift
            if byte < 128:
                return value, offset
        raise ValueError('Invalid DEX unsigned LEB128')

    def type_list(self, offset):
        if not offset:
            return []
        count = self.word(offset)
        indices = struct.unpack_from(f'<{count}H', self.data, offset + 4)
        return [self.types[i] for i in indices]

    def signature(self, method_index):
        offset = self.word(92) + 8 * method_index
        _, proto, name = struct.unpack_from('<HHI', self.data, offset)
        if self.strings[name] != METHOD:
            return None
        offset = self.word(76) + 12 * proto
        arguments = ''.join(self.type_list(self.word(offset + 8)))
        return '(' + arguments + ')' + self.types[self.word(offset + 4)]

    def methods(self, offset):
        found = {}
        if not offset:
            return found
        counts = []
        for _ in range(4):
            count, offset = self.varint(offset)
            counts.append(count)
        for _ in range(sum(counts[:2])):
            _, offset = self.varint(offset)
            _, offset = self.varint(offset)
        for count in counts[2:]:
            index = 0
            for _ in range(count):
                delta, offset = self.varint(offset)
                index += delta
                flags, offset = self.varint(offset)
                code, offset = self.varint(offset)
                signature = self.signature(index)
                if signature:
                    found[signature] = bool(code and not flags & 0x400)
        return found

    def definitions(self):
        for i in range(self.word(96)):
            offset = self.word(100) + 32 * i
            kind, flags, parent, interfaces, _, _, methods, _ = struct.unpack_from('<8I', self.data, offset)
            ancestors = self.type_list(interfaces)
            if parent != 0xffffffff:
                ancestors.append(self.types[parent])
            yield self.types[kind], (flags, ancestors, self.methods(methods))


def check(apk):
    definitions = {}
    with zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            if re.fullmatch(r'classes\d*\.dex', name):
                definitions.update(Dex(archive.read(name)).definitions())
    declared = definitions.get(INTERFACE, (0, [], {}))[2]
    implementations = {}
    for name, (flags, _, _) in definitions.items():
        if flags & (0x200 | 0x400):
            continue
        todo = [name]
        seen = set()
        while todo:
            member = todo.pop()
            if member in seen:
                continue
            seen.add(member)
            if member in definitions:
                todo.extend(definitions[member][1])
        if INTERFACE in seen:
            implementations[name] = any(definitions[member][2].get(ABI, False)
                                        for member in seen if member in definitions)
    return dict(required=ABI, declared=sorted(declared), implementations=implementations,
                ok=ABI in declared and bool(implementations) and all(implementations.values()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk')
    args = parser.parse_args()
    result = check(args.apk)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['ok'] else 1)
