"""Persist reconstructed Scenes into the localization DB and render context cards.

Generic: works on any Scene IR regardless of the adapter that produced it. Joins
each line's source text to `strings` (recovering string_id/loc_index) and backfills
the localization `key` when the adapter recovered one and the column was NULL.
"""
from __future__ import annotations
import sqlite3

from .ir import Scene, Role

SCHEMA = """
CREATE TABLE IF NOT EXISTS scenes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    game       TEXT NOT NULL,
    adapter    TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    npc        TEXT,
    quest      TEXT,
    phase      TEXT,
    confidence REAL,
    n_lines    INTEGER NOT NULL DEFAULT 0,
    UNIQUE(game, source_ref)
);
CREATE TABLE IF NOT EXISTS scene_lines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id     INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,
    role         TEXT NOT NULL,
    speaker_name TEXT,
    node_id      INTEGER,
    loc_key      TEXT,
    string_id    INTEGER REFERENCES strings(id),
    is_choice    INTEGER NOT NULL DEFAULT 0,
    is_exit      INTEGER NOT NULL DEFAULT 0,
    UNIQUE(scene_id, seq)
);
CREATE INDEX IF NOT EXISTS ix_scene_lines_string ON scene_lines(string_id);
CREATE TABLE IF NOT EXISTS scene_meta (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id   INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    field      TEXT NOT NULL,          -- summary | mood | goal | ...
    value      TEXT,
    confidence REAL NOT NULL DEFAULT 0,
    evidence   TEXT,                   -- how it was derived (free text / line refs)
    author     TEXT,                   -- who filled it (e.g. loc-translator)
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(scene_id, field)
);
"""


def set_scene_meta(conn, scene_id: int, field: str, value: str,
                   confidence: float = 0.0, evidence: str = "", author: str = ""):
    conn.execute(
        "INSERT INTO scene_meta(scene_id, field, value, confidence, evidence, author) "
        "VALUES(?,?,?,?,?,?) ON CONFLICT(scene_id, field) DO UPDATE SET "
        "value=excluded.value, confidence=excluded.confidence, evidence=excluded.evidence, "
        "author=excluded.author, updated_at=datetime('now')",
        (scene_id, field, value, confidence, evidence, author))


def get_scene_meta(conn, scene_id: int) -> dict:
    rows = conn.execute("SELECT field, value, confidence, evidence FROM scene_meta WHERE scene_id=?",
                        (scene_id,)).fetchall()
    return {r[0]: {"value": r[1], "confidence": r[2], "evidence": r[3]} for r in rows}


# ---- feedback loop stores -------------------------------------------------
FEEDBACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_findings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    lang        TEXT NOT NULL,
    scene_id    INTEGER,
    string_id   INTEGER,               -- NULL = scene-level finding
    category    TEXT NOT NULL,         -- naturalness|tone|term|calque|register|agreement|...
    naturalness REAL,                  -- 0..1 (the Reviewer's core score)
    verdict     TEXT,                  -- native|awkward|wrong|mistranslation
    problem     TEXT NOT NULL,
    suggestion  TEXT,
    evidence    TEXT,                  -- why (line refs, DEX sense, rule)
    reviewer    TEXT,
    status      TEXT NOT NULL DEFAULT 'open',   -- open|applied|dismissed|curated
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_findings_game ON review_findings(game, lang, status);

-- Reusable, cross-game localization knowledge (SEPARATE from glossary).
CREATE TABLE IF NOT EXISTS translation_decisions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT,                  -- NULL = universal (applies to every game)
    lang        TEXT NOT NULL,
    term_en     TEXT NOT NULL,         -- the EN word/phrase the decision is about
    chosen_tr   TEXT NOT NULL,         -- the chosen target rendering
    reason      TEXT NOT NULL,         -- why this choice
    source      TEXT,                  -- context|dex|glossary|reviewer|curator|human
    confidence  REAL NOT NULL DEFAULT 0,
    rule        TEXT,                  -- the generalized rule, if any
    scope       TEXT NOT NULL DEFAULT 'game',   -- game|universal
    evidence    TEXT,
    approved    INTEGER NOT NULL DEFAULT 0,      -- human gate: 0=proposed, 1=approved
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(game, lang, term_en, chosen_tr)
);
"""


def ensure_feedback_schema(conn):
    conn.executescript(FEEDBACK_SCHEMA)
    _ensure_finding_columns(conn)


def _ensure_finding_columns(conn):
    """judge_category (the local judge's own PROBLEM category, before Claude ever
    looks at it) and wave (which batch this finding came from) — both added after
    the original schema, needed for tools/stats.py's reviewer-disagreement and
    per-wave metrics. Same conditional-ALTER pattern as _ensure_decision_context."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(review_findings)")]
    if "judge_category" not in cols:
        conn.execute("ALTER TABLE review_findings ADD COLUMN judge_category TEXT")
    if "wave" not in cols:
        conn.execute("ALTER TABLE review_findings ADD COLUMN wave TEXT")


def add_finding(conn, game, lang, category, problem, *, scene_id=None, string_id=None,
                naturalness=None, verdict=None, suggestion=None, evidence=None, reviewer=None,
                judge_category=None, wave=None):
    _ensure_finding_columns(conn)
    conn.execute(
        "INSERT INTO review_findings(game, lang, scene_id, string_id, category, naturalness, "
        "verdict, problem, suggestion, evidence, reviewer, judge_category, wave) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (game, lang, scene_id, string_id, category, naturalness, verdict, problem,
         suggestion, evidence, reviewer, judge_category, wave))


def record_decision(conn, lang, term_en, chosen_tr, reason, *, game=None, source=None,
                    confidence=0.0, rule=None, scope="game", evidence=None, approved=0,
                    context=None):
    _ensure_decision_context(conn)
    conn.execute(
        "INSERT INTO translation_decisions(game, lang, term_en, chosen_tr, reason, source, "
        "confidence, rule, scope, evidence, approved, context) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(game, lang, term_en, chosen_tr) DO UPDATE SET reason=excluded.reason, "
        "source=excluded.source, confidence=excluded.confidence, rule=excluded.rule, "
        "scope=excluded.scope, evidence=excluded.evidence, context=excluded.context",
        (game, lang, term_en, chosen_tr, reason, source, confidence, rule, scope, evidence,
         approved, context))


def _ensure_decision_context(conn):
    cols = [r[1] for r in conn.execute("PRAGMA table_info(translation_decisions)")]
    if "context" not in cols:
        conn.execute("ALTER TABLE translation_decisions ADD COLUMN context TEXT")  # domain: quest|economy|menu|…


def cluster_findings(conn, game, lang, min_count=2):
    """Group OPEN findings to surface RECURRING problems — the Curator's raw material.
    Clusters by (category + suggestion head), returns those seen >= min_count with evidence."""
    rows = conn.execute(
        "SELECT category, problem, suggestion, evidence, string_id FROM review_findings "
        "WHERE game=? AND lang=? AND status='open'", (game, lang)).fetchall()
    from collections import defaultdict
    clusters = defaultdict(list)
    for cat, prob, sug, ev, sid in rows:
        head = (sug or prob or "")[:40].lower()
        clusters[(cat, head)].append({"problem": prob, "suggestion": sug, "evidence": ev, "string_id": sid})
    return {k: v for k, v in clusters.items() if len(v) >= min_count}


def approve_decision(conn, decision_id, apply=True):
    """Human gate: mark a proposed decision approved. Approved decisions become the CONTEXTUAL
    knowledge layer (surfaced to the translator via the Context Card / resolve_terms). We only
    push into the flat `glossary` when the decision is a plain canonical term with NO context and
    no existing glossary row for that term — otherwise contextual variants would collide (the
    Coins→Monede/monede case). Contextual variants live in translation_decisions, not the flat list."""
    _ensure_decision_context(conn)
    d = conn.execute("SELECT game, lang, term_en, chosen_tr, rule, reason, context "
                     "FROM translation_decisions WHERE id=?", (decision_id,)).fetchone()
    if not d:
        return False
    conn.execute("UPDATE translation_decisions SET approved=1 WHERE id=?", (decision_id,))
    game, lang, term_en, chosen_tr, rule, reason, context = d
    if apply and not context:
        exists = conn.execute("SELECT 1 FROM glossary WHERE lang=? AND term_en=? "
                              "AND (game IS ? OR game=?)", (lang, term_en, game, game)).fetchone()
        if not exists:
            conn.execute("INSERT INTO glossary(game, lang, term_en, term_tr, note) VALUES(?,?,?,?,?)",
                         (game, lang, term_en, chosen_tr, rule or reason))
    return True


def resolve_terms(conn, game, lang, text, context=None):
    """Contextual glossary: for each known term appearing in `text`, return all its renderings
    (flat glossary default + approved contextual decisions), most-specific first. This is what the
    Context Card shows so the translator picks the right variant per context."""
    _ensure_decision_context(conn)
    low = text.lower()
    out = {}
    for term, tr, note in conn.execute(
            "SELECT term_en, term_tr, note FROM glossary WHERE lang=? AND (game IS NULL OR game=?)",
            (lang, game)):
        if term.lower() in low:
            out.setdefault(term, []).append({"tr": tr, "context": None, "src": "glossary", "note": note})
    for term, tr, ctx, rule, scope in conn.execute(
            "SELECT term_en, chosen_tr, context, rule, scope FROM translation_decisions "
            "WHERE lang=? AND approved=1 AND (game IS NULL OR game=?)", (lang, game)):
        key = term.split(" /")[0].split(" (")[0]
        if key.lower() in low or term.lower() in low:
            out.setdefault(key, []).append({"tr": tr, "context": ctx, "src": "decision", "note": rule})
    # most specific first: contextual matches, then game, then universal/default
    for k in out:
        out[k].sort(key=lambda o: (o["context"] != context, o["context"] is None))
    return out


def apply_finding(conn, finding_id, validator=None, lang="ro"):
    """Apply an approved reviewer suggestion to the actual translation (re-validate), mark applied."""
    f = conn.execute("SELECT string_id, suggestion, game FROM review_findings WHERE id=?",
                     (finding_id,)).fetchone()
    if not f or not f[0] or not f[1]:
        return (False, "no string_id/suggestion")
    sid, suggestion, game = f
    en = conn.execute("SELECT source_text, source_hash FROM strings WHERE id=?", (sid,)).fetchone()
    if validator is not None:
        issues = validator.check(en[0], suggestion)
        if validator.is_blocking(issues):
            return (False, f"suggestion fails validation: {issues}")
    conn.execute("UPDATE translations SET text=?, updated_at=datetime('now') WHERE string_id=? AND lang=?",
                 (suggestion, sid, lang))
    conn.execute("UPDATE review_findings SET status='applied' WHERE id=?", (finding_id,))
    return (True, "applied")


def ensure_schema(conn: sqlite3.Connection):
    conn.executescript(SCHEMA)


def _match_string(conn, game: str, text: str):
    row = conn.execute(
        "SELECT id, loc_index, key FROM strings WHERE game=? AND source_text=?",
        (game, text)).fetchone()
    return row  # (id, loc_index, key) or None


def persist_scene(conn: sqlite3.Connection, game: str, adapter: str, scene: Scene) -> int:
    conf = scene.confidence().value
    npc = scene.npc.value; quest = scene.quest.value; phase = scene.phase.value
    joined = 0
    # bind lines to strings first (also drives confidence recompute)
    for ln in scene.lines:
        if not ln.text.strip():
            continue
        m = _match_string(conn, game, ln.text)
        if m:
            ln.string_id, ln.loc_index = m[0], m[1]
            joined += 1
            if ln.key and not m[2]:           # backfill recovered localization key
                conn.execute("UPDATE strings SET key=? WHERE id=? AND (key IS NULL OR key='')",
                             (ln.key, m[0]))
    conf = scene.confidence().value           # recompute now that string_ids are set
    cur = conn.execute(
        "INSERT INTO scenes(game, adapter, source_ref, npc, quest, phase, confidence, n_lines) "
        "VALUES(?,?,?,?,?,?,?,?) "
        "ON CONFLICT(game, source_ref) DO UPDATE SET adapter=excluded.adapter, npc=excluded.npc, "
        "quest=excluded.quest, phase=excluded.phase, confidence=excluded.confidence, "
        "n_lines=excluded.n_lines",
        (game, adapter, scene.source_ref, npc, quest, phase, conf, len(scene.lines)))
    sid = conn.execute("SELECT id FROM scenes WHERE game=? AND source_ref=?",
                       (game, scene.source_ref)).fetchone()[0]
    conn.execute("DELETE FROM scene_lines WHERE scene_id=?", (sid,))
    for ln in scene.lines:
        conn.execute(
            "INSERT INTO scene_lines(scene_id, seq, role, speaker_name, node_id, loc_key, "
            "string_id, is_choice, is_exit) VALUES(?,?,?,?,?,?,?,?,?)",
            (sid, ln.seq, ln.speaker.role.value, ln.speaker.name.value, ln.node_id,
             ln.key, ln.string_id, int(ln.is_choice), int(ln.is_exit)))
    return sid


def scenes_for_string(conn: sqlite3.Connection, game: str, string_id: int) -> list[int]:
    rows = conn.execute(
        "SELECT DISTINCT scene_id FROM scene_lines WHERE string_id=? "
        "AND scene_id IN (SELECT id FROM scenes WHERE game=?)", (string_id, game)).fetchall()
    return [r[0] for r in rows]


def render_scene(conn: sqlite3.Connection, scene_id: int, lang: str = "ro",
                 highlight_string_id: int | None = None) -> str:
    s = conn.execute("SELECT game, adapter, source_ref, npc, quest, phase, confidence, n_lines "
                     "FROM scenes WHERE id=?", (scene_id,)).fetchone()
    if not s:
        return f"(scene {scene_id} not found)"
    game, adapter, ref, npc, quest, phase, conf, n = s
    out = [f"# SCENE {ref}",
           f"  NPC: {npc or '—'} · quest: {quest or '—'} · phase: {phase or '—'} · "
           f"confidence: {conf} · {n} lines · [{adapter}]", ""]
    rows = conn.execute(
        "SELECT seq, role, speaker_name, string_id, is_choice, is_exit FROM scene_lines "
        "WHERE scene_id=? ORDER BY seq", (scene_id,)).fetchall()
    for seq, role, sp, sid, is_choice, is_exit in rows:
        src = ro = None; loc = None
        if sid:
            r = conn.execute("SELECT loc_index, source_text FROM strings WHERE id=?", (sid,)).fetchone()
            if r: loc, src = r
            t = conn.execute("SELECT text FROM translations WHERE string_id=? AND lang=?",
                             (sid, lang)).fetchone()
            ro = t[0] if t else None
        who = "PLAYER" if role == "player" else (sp.upper() if sp else role.upper())
        disp = (src or "").replace("%MALE_TO_MALE%", "").replace("%FEMALE_TO_MALE%", "").strip()
        mark = " ◀── replica ta" if sid and sid == highlight_string_id else ""
        opt = "  » " if is_choice else "  "
        out.append(f"{opt}[{who}] {disp or '(no text)'}{mark}")
        if sid:
            ro_disp = repr(ro) if ro else "—"
            out.append(f"        loc_index={loc}  RO: {ro_disp}")
    return "\n".join(out)
