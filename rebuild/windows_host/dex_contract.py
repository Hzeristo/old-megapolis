"""Read class data of the pinned APK, so a Java lookup cannot invent an application method."""

from __future__ import annotations

from functools import lru_cache
from io import BytesIO
from struct import unpack_from
from zipfile import ZipFile
import re


def members(data: bytes):
    if data[:4] != b"dex\n":
        raise ValueError("missing DEX")

    def word(off):
        return unpack_from("<I", data, off)[0]

    def leb(off):
        v = 0
        for i in range(5):
            byte = data[off + i]
            v |= (byte & 127) << (7 * i)
            if byte < 128:
                return v, off + i + 1
        raise ValueError("bad DEX ULEB128")

    strings, types, protos, fields, methods = (word(i) for i in (60, 68, 76, 84, 92))

    @lru_cache(maxsize=None)
    def string(i):
        _, pos = leb(word(strings + 4 * i))
        return data[pos : data.index(0, pos)].decode("utf-8", "replace")

    @lru_cache(maxsize=None)
    def desc(i):
        return string(word(types + i * 4))

    @lru_cache(maxsize=None)
    def proto(i):
        ret, params = unpack_from("<II", data, protos + 12 * i + 4)
        args = ()
        if params:
            n = word(params)
            args = unpack_from("<" + "H" * n, data, params + 4)
        return "(" + "".join(map(desc, args)) + ")" + desc(ret)

    count, base = unpack_from("<II", data, 96)
    for off in range(base, base + count * 32, 32):
        name = desc(word(off))
        if not name.startswith("Lcom/socialquantum/"):
            continue
        parent = word(off + 8)
        pos = word(off + 24)
        found = set()
        if pos:
            sizes = []
            for _ in range(4):
                n, pos = leb(pos)
                sizes.append(n)
            for group, n in enumerate(sizes):
                idx = 0
                field = group < 2
                for _ in range(n):
                    delta, pos = leb(pos)
                    flags, pos = leb(pos)
                    idx += delta
                    if not field:
                        _, pos = leb(pos)
                    owner, t, key = unpack_from("<HHI", data, (fields if field else methods) + 8 * idx)
                    if desc(owner) != name:
                        raise ValueError("bad DEX class data owner")
                    kind = "Get" + ("Static" if flags & 8 else "") + ("FieldID" if field else "MethodID")
                    found.add(kind + " " + string(key) + (desc(t) if field else proto(t)))
        yield name[1:-1], None if parent == 0xFFFFFFFF else desc(parent)[1:-1], found


def contract(apk):
    classes = {}
    with ZipFile(BytesIO(apk)) as z:
        for path in z.namelist():
            if re.fullmatch(r"classes[0-9]*\.dex", path):
                for name, parent, defined in members(z.read(path)):
                    classes[name] = (parent, defined)
    keys = set()
    for name in classes:
        current = name
        seen = set()
        while current in classes and current not in seen:
            seen.add(current)
            current, defined = classes[current]
            for key in defined:
                kind, tail = key.split(" ", 1)
                keys.add(f"{kind} {name}.{tail}")
    return keys
