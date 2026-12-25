"""ContainerReader for Unreal Engine `.pak` archives (AES-256-ECB index + entries).

Engine-specific, game-agnostic: any UE pak with a known key works. Handles both
plaintext entries (bEncrypted=0, e.g. Game.locres) and AES-encrypted entries
(bEncrypted=1, e.g. cooked Blueprint/dialogue assets) — the byte at offset 48 of
the 53-byte uncompressed inline FPakEntry header tells them apart. Only the
uncompressed layout is implemented (sufficient for this pak family); compressed
entries are skipped with a clear error.
"""
from __future__ import annotations
import os
import struct

from ..contracts import ContainerReader

try:
    from Crypto.Cipher import AES
except ImportError:  # pragma: no cover
    AES = None

_MAGIC = b"\xe1\x12\x6f\x5a"          # UE pak footer magic
_ENTRY_HEADER = 53                     # uncompressed inline FPakEntry size
_ENC_FLAG_OFF = 48                     # bEncrypted byte within that header


class UEPakReader(ContainerReader):
    def __init__(self, pak_path: str, aes_key_hex: str):
        if AES is None:
            raise RuntimeError("pycryptodome required: pip install pycryptodome")
        self.pak_path = pak_path
        self.key = bytes.fromhex(aes_key_hex)
        self._f = open(pak_path, "rb")
        self._entries: dict[str, int] = {}
        self._enc_blob = b""
        self._read_index()

    # -- index ------------------------------------------------------------
    def _dec(self, b: bytes) -> bytes:
        return AES.new(self.key, AES.MODE_ECB).decrypt(b)

    def _read_index(self):
        f = self._f
        sz = os.path.getsize(self.pak_path)
        f.seek(sz - 221); tail = f.read()
        i = tail.find(_MAGIC)
        idx_off = struct.unpack("<q", tail[i + 8:i + 16])[0]
        idx_sz = struct.unpack("<q", tail[i + 16:i + 24])[0]
        f.seek(idx_off)
        idx = self._dec(f.read((idx_sz + 15) // 16 * 16))
        o = [0]
        def rd(fmt):
            s = struct.calcsize(fmt); v = struct.unpack_from("<" + fmt, idx, o[0]); o[0] += s; return v
        def rstr():
            (ln,) = rd("i")
            if ln == 0: return ""
            b = idx[o[0]:o[0] + ln]; o[0] += ln; return b.decode("latin1").rstrip("\x00")
        rstr(); rd("i"); rd("Q"); (bPHI,) = rd("i")
        if bPHI: rd("q"); rd("q"); o[0] += 20
        rd("i"); (fdi_off,) = rd("q"); (fdi_sz,) = rd("q"); o[0] += 20
        (enc_sz,) = rd("i"); self._enc_blob = idx[o[0]:o[0] + enc_sz]
        f.seek(fdi_off)
        fdi = self._dec(f.read((fdi_sz + 15) // 16 * 16)); p = [0]
        def r2(fmt):
            s = struct.calcsize(fmt); v = struct.unpack_from("<" + fmt, fdi, p[0]); p[0] += s; return v
        def rs2():
            (ln,) = r2("i")
            if ln == 0: return ""
            b = fdi[p[0]:p[0] + ln]; p[0] += ln; return b.decode("latin1").rstrip("\x00")
        (nd,) = r2("i")
        for _ in range(nd):
            dpath = rs2(); (nf,) = r2("i")
            for _ in range(nf):
                fn = rs2(); (eoff,) = r2("i"); self._entries[dpath + fn] = eoff

    def _decode_entry(self, eoff: int):
        b = self._enc_blob; p = eoff
        (V,) = struct.unpack_from("<I", b, p); p += 4
        method = (V >> 23) & 0x3f
        if V & (1 << 31): (Off,) = struct.unpack_from("<I", b, p); p += 4
        else:             (Off,) = struct.unpack_from("<Q", b, p); p += 8
        if V & (1 << 30): (U,) = struct.unpack_from("<I", b, p); p += 4
        else:             (U,) = struct.unpack_from("<Q", b, p); p += 8
        return Off, (U if method == 0 else None), method

    # -- ContainerReader --------------------------------------------------
    def list_paths(self) -> list[str]:
        return list(self._entries)

    def read(self, path: str) -> bytes:
        if path not in self._entries:
            raise KeyError(path)
        off, size, method = self._decode_entry(self._entries[path])
        if method != 0:
            raise NotImplementedError(f"compressed entry not supported: {path}")
        f = self._f
        f.seek(off); hdr = f.read(_ENTRY_HEADER)
        f.seek(off + _ENTRY_HEADER)
        if hdr[_ENC_FLAG_OFF]:                       # bEncrypted
            raw = f.read((size + 15) // 16 * 16)
            return self._dec(raw)[:size]
        return f.read(size)
