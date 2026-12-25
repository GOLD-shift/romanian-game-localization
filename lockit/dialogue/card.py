"""Translator Context Card — the rich, provenance-carrying brief the translator sees.

Deterministic assembly from persisted scenes + character profiles + glossary. The
model-inferred fields (summary/mood/goal, and profile.tone when not curated) are
left as `unknown` Attrs here; the translator/curator agents fill them and the
values flow back with their own Evidence. Nothing here knows the game or engine —
it consumes only the IR-shaped rows the store wrote.
"""
from __future__ import annotations
import sqlite3
from dataclasses import dataclass, field

from .ir import Scene, Line, Speaker, Role, Attr, CharacterProfile
from .contracts import CharacterProfileProvider, GameProfile, compose_providers


@dataclass
class ContextCard:
    scene: Scene
    profiles: dict
    glossary_hits: list          # (term_en, term_tr, note)
    lang: str
    highlight_string_id: int | None = None


def _load_scene(conn: sqlite3.Connection, scene_id: int) -> Scene | None:
    s = conn.execute("SELECT source_ref, npc, quest, phase, confidence FROM scenes WHERE id=?",
                     (scene_id,)).fetchone()
    if not s:
        return None
    lines = []
    rows = conn.execute(
        "SELECT seq, role, speaker_name, loc_key, string_id, is_choice, is_exit "
        "FROM scene_lines WHERE scene_id=? ORDER BY seq", (scene_id,)).fetchall()
    for seq, role, sp, key, sid, is_choice, is_exit in rows:
        text = ""
        loc = None
        if sid:
            r = conn.execute("SELECT loc_index, source_text FROM strings WHERE id=?", (sid,)).fetchone()
            if r:
                loc, text = r[0], r[1]
        ln = Line(seq=seq, speaker=Speaker(role=Role(role), name=Attr(sp, 0.6 if sp else 0.0)),
                  text=text, key=key, string_id=sid, loc_index=loc,
                  is_choice=bool(is_choice), is_exit=bool(is_exit))
        lines.append(ln)
    scene = Scene(source_ref=s[0], lines=lines)
    if s[1]: scene.npc = Attr(s[1], 0.9)
    if s[2]: scene.quest = Attr(s[2], 0.9)
    if s[3]: scene.phase = Attr(s[3], 0.9)
    # model-inferred meta filled by the translator agent (Evidence = INFERRED)
    from .ir import Evidence, EvidenceKind
    meta = conn.execute("SELECT field, value, confidence, evidence FROM scene_meta WHERE scene_id=?",
                        (scene_id,)).fetchall()
    for f, val, conf, ev in meta:
        if val is None:
            continue
        a = Attr(val, conf or 0.0, [Evidence(EvidenceKind.INFERRED, ev or "translator", "scene meta")])
        if f in ("summary", "mood", "goal"):
            setattr(scene, f, a)
    scene.participants = sorted({l.speaker.name.value for l in lines
                                 if l.speaker.role == Role.NPC and l.speaker.name.value})
    return scene


import re as _re
_GENDER = _re.compile(r"%(MALE|FEMALE)_TO_(MALE|FEMALE)%")


def _speaker_gender(text: str):
    """First gender token = the SPEAKER's gender (reliable signal from UE agreement markers)."""
    m = _GENDER.search(text or "")
    return {"MALE": "male", "FEMALE": "female"}.get(m.group(1)) if m else None


def npc_gender(scene: Scene):
    """Aggregate NPC-line markers → the NPC speaker's gender + a mismatch flag vs the path label."""
    from collections import Counter
    votes = Counter()
    for l in scene.lines:
        if l.speaker.role == Role.NPC:
            g = _speaker_gender(l.text)
            if g:
                votes[g] += 1
    if not votes:
        return None, False
    gender = votes.most_common(1)[0][0]
    # crude mismatch flag: path label is a proper-name string; we can't know its gender for sure,
    # so we only surface the detected gender + note that it OVERRIDES the path label when female.
    return gender, (gender == "female")


def _glossary_hits(conn, game: str, lang: str, scene: Scene):
    """Contextual glossary hits for the scene: each term with all its renderings
    (default + approved contextual decisions), via the resolver."""
    from . import store
    blob = " ".join(l.text for l in scene.lines)
    return store.resolve_terms(conn, game, lang, blob, context="dialog")


def build_card(conn, game: str, scene_id: int, lang: str,
               game_profile: GameProfile,
               providers: list[CharacterProfileProvider],
               highlight_string_id: int | None = None) -> ContextCard | None:
    scene = _load_scene(conn, scene_id)
    if scene is None:
        return None
    profiles = {}
    for name in scene.participants:
        prof = CharacterProfile(name=name)
        prof = compose_providers(prof, scene, None, game_profile, providers)
        profiles[name] = prof
    hits = _glossary_hits(conn, game, lang, scene)
    return ContextCard(scene=scene, profiles=profiles, glossary_hits=hits, lang=lang,
                       highlight_string_id=highlight_string_id)


def _attr(a: Attr) -> str:
    if not a.known:
        return "—"
    ev = "; ".join(str(e) for e in a.evidence) if a.evidence else ""
    return f"{a.value}  ⟨{a.confidence} · {ev}⟩" if ev else f"{a.value} ⟨{a.confidence}⟩"


def render_card(conn, card: ContextCard) -> str:
    sc = card.scene
    out = [f"# CONTEXT CARD — {sc.source_ref.split('/')[-1]}"]
    out.append(f"  quest: {_attr(sc.quest)} · phase: {_attr(sc.phase)} · "
               f"confidence: {sc.confidence().value}")
    out.append(f"  summary: {_attr(sc.summary)}")
    out.append(f"  mood: {_attr(sc.mood)} · goal: {_attr(sc.goal)}")
    out.append("")
    gender, mismatch = npc_gender(sc)
    if gender:
        warn = ("  ⚠ replicile NPC sunt FEMININE — eticheta din path poate fi greșită "
                "(NPC secundar / alt personaj); voce feminină") if mismatch else ""
        out.append(f"  NPC gender (din markeri): {gender}{warn}")
    out.append("## Participanți")
    for name, p in card.profiles.items():
        out.append(f"  • {name}")
        out.append(f"      occupation: {_attr(p.occupation)}")
        out.append(f"      age: {_attr(p.age)} · relationship: {_attr(p.relationship)}")
        out.append(f"      tone: {_attr(p.tone)}")
        if p.notes.known: out.append(f"      notes: {_attr(p.notes)}")
    if card.glossary_hits:
        out.append("")
        out.append("## Termeni glosar în scenă (folosește-i consecvent)")
        for en, options in card.glossary_hits.items():
            rends = " · ".join(
                f"{o['tr']}" + (f" [{o['context']}]" if o["context"] else "") for o in options)
            note = next((o["note"] for o in options if o["note"]), None)
            out.append(f"  {en} → {rends}" + (f"  ({note})" if note else ""))
    out.append("")
    out.append("## Scenă (tradu ÎNTREAGA scenă, nu replica izolată)")
    for l in sc.lines:
        who = "PLAYER" if l.speaker.role == Role.PLAYER else (
              l.speaker.name.value.upper() if l.speaker.name.value else l.speaker.role.value.upper())
        disp = l.text.replace("%MALE_TO_MALE%", "").replace("%FEMALE_TO_MALE%", "").strip()
        if not disp:
            continue
        mark = "  ◀── replica ta" if l.string_id and l.string_id == card.highlight_string_id else ""
        opt = "  » " if l.is_choice else "    "
        ro = conn.execute("SELECT text FROM translations WHERE string_id=? AND lang=?",
                          (l.string_id, card.lang)).fetchone() if l.string_id else None
        out.append(f"{opt}[{who}] {disp}{mark}")
        out.append(f"          loc_index={l.loc_index}  RO: {ro[0] if ro else '—'}")
    return "\n".join(out)
