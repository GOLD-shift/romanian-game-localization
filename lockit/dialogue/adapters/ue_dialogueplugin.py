"""DialogueAdapter for Unreal Engine games built on `/Script/DialoguePlugin`.

Engine/plugin-specific — this is the ONLY layer that knows DialoguePlugin's
schema (Dialogue.Data = array of DialogueNode structs with id/isPlayer/Text/Links/
bIsExitNode). It parses cooked .uasset/.uexp pairs and emits engine-agnostic
`Scene`/`Line` IR. Game-specific path conventions come in via `GameProfile.path_meta`,
so a different DialoguePlugin game needs config, not a new adapter.
"""
from __future__ import annotations
import struct
from typing import Iterator

from ..contracts import ContainerReader, DialogueAdapter, GameProfile
from ..ir import Scene, Line, Speaker, Role, Attr, Evidence, EvidenceKind


# ---- minimal cooked-UE reader (name table + tagged properties) -----------
class _R:
    def __init__(s, d, o=0): s.d, s.o = d, o
    def i8(s): v = struct.unpack_from("<b", s.d, s.o)[0]; s.o += 1; return v
    def u8(s): v = s.d[s.o]; s.o += 1; return v
    def i32(s): v = struct.unpack_from("<i", s.d, s.o)[0]; s.o += 4; return v
    def u32(s): v = struct.unpack_from("<I", s.d, s.o)[0]; s.o += 4; return v
    def i64(s): v = struct.unpack_from("<q", s.d, s.o)[0]; s.o += 8; return v
    def f32(s): v = struct.unpack_from("<f", s.d, s.o)[0]; s.o += 4; return v
    def fstr(s):
        ln = s.i32()
        if ln == 0: return ""
        if ln > 0:
            b = s.d[s.o:s.o + ln]; s.o += ln; return b.decode("latin1").rstrip("\x00")
        n = -ln; b = s.d[s.o:s.o + n * 2]; s.o += n * 2; return b.decode("utf-16-le").rstrip("\x00")


def _name_table(d: bytes) -> list[str]:
    r = _R(d)
    assert r.u32() == 0x9E2A83C1, "bad UE package tag"
    r.i32(); r.i32(); r.i32(); r.i32()          # legacy, ue3, ue4, licensee
    cv = r.i32(); r.o += cv * 20                 # custom versions
    r.i32(); r.fstr(); r.u32()                   # totalHdr, folder, pkgflags
    name_count = r.i32(); name_off = r.i32()
    r.o = name_off
    names = []
    for _ in range(name_count):
        names.append(r.fstr()); r.o += 4          # + 2x uint16 hashes (cooked)
    return names


def _read_ftext(r: _R) -> dict:
    r.i32()                                       # flags
    hist = r.i8()
    if hist == 0:
        ns = r.fstr(); key = r.fstr(); src = r.fstr()
        return {"key": key, "source": src}
    if hist == -1:
        has = r.i32(); s = r.fstr() if has else ""
        return {"key": "", "source": s}
    return {"key": "", "source": ""}


def _props(r: _R, names: list[str], depth=0) -> list[tuple]:
    def nm():
        idx = r.i32(); r.i32()
        return names[idx] if 0 <= idx < len(names) else f"?{idx}"
    out = []
    guard = 0
    while True:
        guard += 1
        if guard > 5000 or r.o >= len(r.d): break
        name = nm()
        if name == "None": break
        ptype = nm(); size = r.i32(); r.i32()      # size, array_index
        if ptype == "BoolProperty":
            val = bool(r.u8())
            if r.u8(): r.o += 16
            out.append((name, val)); continue
        if ptype == "StructProperty":
            r.i32(); r.i32(); r.o += 16             # struct name (FName) + guid
            if r.u8(): r.o += 16
            r.o += size; out.append((name, "<struct>")); continue
        if ptype == "ArrayProperty":
            inner = nm()
            if r.u8(): r.o += 16
            end = r.o + size
            out.append((name, _read_array(r, names, inner, end, depth))); continue
        if ptype in ("EnumProperty", "ByteProperty"):
            nm()
            if r.u8(): r.o += 16
            out.append((name, nm())); continue
        if r.u8(): r.o += 16
        end = r.o + size
        if ptype == "IntProperty": val = r.i32()
        elif ptype == "TextProperty": val = _read_ftext(r)
        elif ptype == "NameProperty": val = nm()
        elif ptype == "StrProperty": val = r.fstr()
        elif ptype == "ObjectProperty": val = r.i32()
        else: val = None
        r.o = end
        out.append((name, val))
    return out


def _read_array(r: _R, names, inner, end, depth):
    count = r.i32(); items = []
    if inner == "StructProperty":
        # one inner property tag: FName name(2 i32), FName type(2 i32),
        # int32 size, int32 array_index, FName struct(2 i32), FGuid(16), hasGuid(1)
        r.i32(); r.i32(); r.i32(); r.i32(); r.i32(); r.i32()
        r.i32(); r.i32(); r.o += 16                # struct name (FName) + guid
        if r.u8(): r.o += 16
        for _ in range(count):
            if r.o >= end: break
            items.append(dict(_props(r, names, depth + 1)))
    elif inner in ("ObjectProperty", "IntProperty"):
        for _ in range(count): items.append(r.i32())
    elif inner == "NameProperty":
        for _ in range(count):
            idx = r.i32(); r.i32()
            items.append(names[idx] if 0 <= idx < len(names) else idx)
    else:
        r.o = end
    return items


def _find_nodes(uasset: bytes, uexp: bytes) -> list[dict]:
    """Locate the Dialogue.Data array and return its DialogueNode dicts."""
    names = _name_table(uasset)
    try:
        data_idx = names.index("Data")
    except ValueError:
        return []
    target = struct.pack("<i", data_idx)
    start = 0
    while True:
        start = uexp.find(target, start)
        if start < 0: return []
        try:
            for name, val in _props(_R(uexp, start), names):
                if name == "Data" and isinstance(val, list) and val and isinstance(val[0], dict):
                    return val
        except Exception:
            pass
        start += 1


# ---- the adapter ---------------------------------------------------------
class UEDialoguePluginAdapter(DialogueAdapter):
    name = "ue_dialogueplugin"

    def scenes(self, reader: ContainerReader, profile: GameProfile) -> Iterator[Scene]:
        globs = profile.dialogue_globs or ["/Dialogues/", ".uexp"]
        seen = set()
        for path in reader.list_paths():
            if not path.endswith(".uexp"):
                continue
            if not all(g.lower() in path.lower() for g in _plain(globs)):
                continue
            base = path[:-5]
            if base in seen:
                continue
            seen.add(base)
            scene = self._scene(reader, profile, base)
            if scene is not None:
                yield scene

    def _scene(self, reader, profile, base: str):
        try:
            uasset = reader.read(base + ".uasset")
            uexp = reader.read(base + ".uexp")
        except (KeyError, NotImplementedError):
            return None
        raw = _find_nodes(uasset, uexp)
        if not raw:
            return None
        nodes = {n.get("id"): n for n in raw if "id" in n}
        targeted = {t for n in raw for t in (n.get("Links") or [])}
        starts = [nid for nid in nodes if nid not in targeted] or ([min(nodes)] if nodes else [])

        lines: list[Line] = []
        order: list[int] = []
        seen: set[int] = set()

        def walk(nid):
            if nid in seen or nid not in nodes:
                return
            seen.add(nid); order.append(nid)
            for child in (nodes[nid].get("Links") or []):
                walk(child)
        for s in starts:
            walk(s)
        for nid in nodes:              # include any unreachable nodes, in id order
            if nid not in seen:
                walk(nid)

        for seq, nid in enumerate(order):
            n = nodes[nid]
            txt = n.get("Text") if isinstance(n.get("Text"), dict) else {}
            links = n.get("Links") or []
            role = Role.PLAYER if n.get("isPlayer") else Role.NPC
            src = (txt.get("source") or "")
            if role == Role.NPC and not src.strip() and not links:
                role = Role.SYSTEM
            lines.append(Line(
                seq=seq,
                speaker=Speaker(role=role, name=self._speaker_name(profile, base, role)),
                text=src,
                node_id=nid,
                key=(txt.get("key") or None),
                links=list(links),
                is_choice=self._is_choice(n, nodes),
                is_exit=bool(n.get("bIsExitNode")),
            ))

        meta = (profile.path_meta(base) if profile.path_meta else {}) or {}
        scene = Scene(source_ref=base, lines=lines)
        scene.participants = [p for p in [meta.get("npc")] if p]
        if meta.get("npc"):
            scene.npc = Attr(meta["npc"], 0.9, [Evidence(EvidenceKind.PATH, base.split("/")[-1], "npc from path")])
        if meta.get("quest"):
            scene.quest = Attr(meta["quest"], 0.9, [Evidence(EvidenceKind.PATH, meta["quest"], "quest from path")])
        if meta.get("phase"):
            scene.phase = Attr(meta["phase"], 0.9, [Evidence(EvidenceKind.PATH, meta["phase"], "phase from path")])
        return scene

    @staticmethod
    def _is_choice(node, nodes) -> bool:
        # a player line whose parent hub fans out to several player options
        return bool(node.get("isPlayer"))

    @staticmethod
    def _speaker_name(profile, base, role) -> Attr:
        if role == Role.PLAYER:
            return Attr("player", 1.0, [Evidence(EvidenceKind.STRUCTURED, "isPlayer", "engine flag")])
        meta = (profile.path_meta(base) if profile.path_meta else {}) or {}
        if meta.get("npc"):
            return Attr(meta["npc"], 0.6,
                        [Evidence(EvidenceKind.PATH, base.split("/")[-1],
                                  "primary NPC from path; secondary speaker not resolved")])
        return Attr.unknown("npc name not in path")


def _plain(globs):
    """Reduce simple globs to substring needles (full glob matching not needed)."""
    return [g.strip("*") for g in globs if g not in ("**", "*")]
