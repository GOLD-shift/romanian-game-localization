"""Release-zip helpers (pattern from MD 27 Jul 2026, reused on Metro 19 Nov 2026).

- texts for the recipient: placeholders {NAME} filled, no cedilla, CRLF + UTF-8 BOM (else
  Notepad shows mojibake);
- leak scan: nothing from this computer (paths, user name, vault) may ship in a readable file;
- the zip is re-opened after writing and every member compared.
The game-specific gate (artifact == translations, engine checks) stays in the game's script.
"""
import hashlib
import re
import zipfile

from . import romanian

# drive paths (but not the registry path HKCU:\) and local install folders
LEAKS = [r"(?<![A-Za-z])[A-Za-z]:[\\/]", "SteamLibrary",
         "XBOX games", "AppData"]
assert len(LEAKS) == 4, "a comment swallowed part of LEAKS"
BINARY_EXT = (".lng", ".bin", ".512", ".1024", ".2048", ".locres", ".pak", ".utoc", ".ucas", ".dds", ".png")


class PackageError(Exception):
    pass


def crlf(s):
    return s.replace("\r\n", "\n").replace("\n", "\r\n")


def text_for_recipient(template, values):
    t = template
    for k, v in values.items():
        t = t.replace("{" + k + "}", str(v))
    left = re.findall(r"\{[A-Z_]+\}", t)
    if left:
        raise PackageError(f"substituenți necompletați {left}")
    if romanian.has_cedilla(t):
        raise PackageError("sedile în text")
    return b"\xef\xbb\xbf" + crlf(t).encode("utf-8")


def leak_check(members, extra_patterns=()):
    for name, data in members.items():
        if name.lower().endswith(BINARY_EXT):
            continue
        s = data.decode("utf-8-sig", errors="replace")
        for pat in list(LEAKS) + list(extra_patterns):
            if re.search(pat, s):
                raise PackageError(f"{name} conține „{pat}” - o cale/nume de pe calculatorul tău")


def write_zip(path, members):
    """members: {archive_name: bytes}. Writes, re-reads, compares every member."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in members.items():
            z.writestr(name, data)
    with zipfile.ZipFile(path) as z:
        for name, data in members.items():
            if hashlib.md5(z.read(name)).digest() != hashlib.md5(data).digest():
                raise PackageError(f"{name} diferă după recitirea arhivei")
