"""Knowledge store — the canonical, machine-readable long-term memory of the framework.

SQLite is the source of truth (this table); Obsidian is generated/synced FROM it for
humans. One reusable fact = one categorized row with provenance (reason/evidence/
confidence) and an **Impact** cache (how many scenes/NPCs/files/rules a change to it
would touch) so "if I change the Merchant rule, what does it affect?" is answerable.

Do NOT store transient/debug/formatting noise — only knowledge likely useful weeks or
months later (decisions, rules, lessons, architecture, bugs, parser/engine discoveries,
workflow improvements, translator/reviewer guidelines). Merge similar entries; update
in place instead of duplicating.
"""
from __future__ import annotations
import sqlite3

CATEGORIES = ("Decision", "Bug", "Rule", "Lesson", "Architecture", "Glossary",
              "Workflow", "ADR", "Engine Knowledge", "Translator Guideline",
              "Reviewer Guideline")

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    category      TEXT NOT NULL,
    title         TEXT NOT NULL,
    summary       TEXT NOT NULL,
    detail        TEXT,
    reason        TEXT,
    evidence      TEXT,
    confidence    REAL NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'active',   -- active|proposed|superseded|deprecated
    game          TEXT,                             -- NULL = framework-wide / cross-game
    match_term    TEXT,                             -- EN trigger used to compute Impact (optional)
    related_files TEXT,                             -- CSV
    related_scene TEXT,                             -- CSV of scene source_refs / ids
    related_quest TEXT,
    related_npc   TEXT,
    tags          TEXT,                             -- CSV
    decision_id   INTEGER,                          -- optional link to translation_decisions(id)
    -- Impact cache (recomputed by compute_impact):
    impact_scenes INTEGER,
    impact_npcs   INTEGER,
    impact_files  INTEGER,
    impact_rules  INTEGER,
    impact_at     TEXT,
    created_date  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_date  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(category, title)
);
CREATE INDEX IF NOT EXISTS ix_knowledge_cat ON knowledge(category, status);
"""


def ensure_schema(conn):
    conn.executescript(SCHEMA)


def add(conn, category, title, summary, **f):
    """Insert or UPDATE-in-place (merge by category+title — never blind-duplicate)."""
    if category not in CATEGORIES:
        raise ValueError(f"unknown category {category!r}; use one of {CATEGORIES}")
    cols = ("detail", "reason", "evidence", "confidence", "status", "game", "match_term",
            "related_files", "related_scene", "related_quest", "related_npc", "tags", "decision_id")
    vals = {k: f.get(k) for k in cols}
    vals["status"] = vals["status"] or "active"
    vals["confidence"] = vals["confidence"] if vals["confidence"] is not None else 0.0
    conn.execute(
        f"INSERT INTO knowledge(category,title,summary,{','.join(cols)}) "
        f"VALUES(?,?,?,{','.join('?' for _ in cols)}) "
        "ON CONFLICT(category,title) DO UPDATE SET summary=excluded.summary,"
        + ",".join(f"{c}=excluded.{c}" for c in cols)
        + ",updated_date=datetime('now')",
        (category, title, summary, *[vals[c] for c in cols]))
    return conn.execute("SELECT id FROM knowledge WHERE category=? AND title=?",
                       (category, title)).fetchone()[0]


def compute_impact(conn, kid) -> dict:
    """Cache how much a change to this knowledge entry would touch, via its match_term.

    Scenes/files/NPCs = scenes containing the term in their source text; rules = decisions
    referencing it. Requires the scenes/scene_lines tables (dialogue store) to be populated."""
    row = conn.execute("SELECT game, match_term FROM knowledge WHERE id=?", (kid,)).fetchone()
    if not row:
        return {}
    game, term = row
    imp = {"impact_scenes": 0, "impact_npcs": 0, "impact_files": 0, "impact_rules": 0}
    if term:
        like = f"%{term}%"
        scene_ids = [r[0] for r in conn.execute(
            "SELECT DISTINCT sl.scene_id FROM scene_lines sl JOIN strings s ON s.id=sl.string_id "
            "WHERE s.source_text LIKE ? AND (? IS NULL OR s.game=?)", (like, game, game))]
        imp["impact_scenes"] = len(scene_ids)
        if scene_ids:
            q = ",".join("?" * len(scene_ids))
            imp["impact_files"] = conn.execute(
                f"SELECT COUNT(DISTINCT source_ref) FROM scenes WHERE id IN ({q})", scene_ids).fetchone()[0]
            imp["impact_npcs"] = conn.execute(
                f"SELECT COUNT(DISTINCT npc) FROM scenes WHERE id IN ({q}) AND npc IS NOT NULL",
                scene_ids).fetchone()[0]
        try:
            imp["impact_rules"] = conn.execute(
                "SELECT COUNT(*) FROM translation_decisions WHERE term_en LIKE ? OR rule LIKE ?",
                (like, like)).fetchone()[0]
        except sqlite3.OperationalError:
            pass
    conn.execute("UPDATE knowledge SET impact_scenes=?,impact_npcs=?,impact_files=?,impact_rules=?,"
                 "impact_at=datetime('now') WHERE id=?",
                 (imp["impact_scenes"], imp["impact_npcs"], imp["impact_files"], imp["impact_rules"], kid))
    return imp


def get(conn, kid):
    return conn.execute("SELECT * FROM knowledge WHERE id=?", (kid,)).fetchone()


def list_entries(conn, category=None, status="active"):
    if category:
        return conn.execute("SELECT * FROM knowledge WHERE category=? AND status=? ORDER BY updated_date DESC",
                           (category, status)).fetchall()
    return conn.execute("SELECT * FROM knowledge WHERE status=? ORDER BY category, updated_date DESC",
                       (status,)).fetchall()
