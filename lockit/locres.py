"""UE LocRes v3 (Optimized_CityHash64_UTF16) reader/writer.

Format notes (proven on Medieval Dynasty v2.2.0.8, but this is the standard UE4/5
optimized LocRes layout, so it generalizes to other UE games using the same
version byte):
  - byte 0..15 : magic GUID  0x0E14748072... (LocResMagic)
  - byte 16    : version (3 = Optimized_CityHash64_UTF16)
  - byte 17..24: int64 offset to the localized-string ARRAY (table at file end)
  - [header .. strArrOff) : namespace/key hash index that points INTO the table
                            by array index. We keep these bytes byte-for-byte and
                            only rewrite the table, so hashes/keys stay valid.
  - table @ strArrOff : int32 num, then num * (FString text, int32 refcount)

FString encoding:
  - len == 0        -> empty string
  - len  > 0        -> ASCII/UTF-8, `len` bytes incl. trailing NUL
  - len  < 0        -> UTF-16LE, `-len` code units incl. trailing NUL

We rewrite only the table, so the whole hash index stays valid: translations are
addressed purely by their positional array index, which never changes as long as
the same source Game_en.locres is used to build.
"""
from __future__ import annotations
import struct
from dataclasses import dataclass


@dataclass
class LocRes:
    header: bytes            # bytes [0:strArrOff], kept identical on rebuild
    num: int                 # number of localized strings
    rows: list[tuple[str, int]]   # [(text, refcount), ...] in array order

    def texts(self) -> list[str]:
        return [t for t, _ in self.rows]


def _read_fstring(d: bytes, o: int) -> tuple[str, int]:
    (ln,) = struct.unpack('<i', d[o:o + 4]); o += 4
    if ln == 0:
        return "", o
    if ln > 0:
        return d[o:o + ln][:-1].decode('utf-8', 'replace'), o + ln
    n = -ln
    return d[o:o + n * 2][:-2].decode('utf-16-le', 'replace'), o + n * 2


def _write_fstring(s: str) -> bytes:
    if all(ord(c) < 128 for c in s):
        b = s.encode('ascii') + b'\x00'
        return struct.pack('<i', len(b)) + b
    b = s.encode('utf-16-le') + b'\x00\x00'
    return struct.pack('<i', -(len(s) + 1)) + b


def read(path: str) -> LocRes:
    d = open(path, 'rb').read()
    (str_arr_off,) = struct.unpack('<q', d[17:25])
    o = str_arr_off
    (num,) = struct.unpack('<i', d[o:o + 4]); o += 4
    rows: list[tuple[str, int]] = []
    for _ in range(num):
        s, o = _read_fstring(d, o)
        (rc,) = struct.unpack('<i', d[o:o + 4]); o += 4
        rows.append((s, rc))
    return LocRes(header=d[:str_arr_off], num=num, rows=rows)


def build(src: LocRes, overrides: dict[int, str]) -> bytes:
    """Rebuild the file bytes. `overrides` maps array index -> replacement text;
    any index not present keeps the source text. Structure/refcounts preserved."""
    out = bytearray(src.header)
    out += struct.pack('<i', src.num)
    for i, (text, rc) in enumerate(src.rows):
        s = overrides.get(i, text)
        out += _write_fstring(s) + struct.pack('<i', rc)
    return bytes(out)
