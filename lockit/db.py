"""SQLite source of truth for all localization work.

Multi-game, multi-language. `strings` holds source text (addressed by its
positional index in the source .locres). `translations` holds one row per
(string, language) with QA status. `glossary` keeps terminology consistent.

Staleness: each source string has a source_hash. A translation records the
source_hash it was made against, so a game update that changes the English is
detectable (translation.source_hash != strings.source_hash => stale).
"""
from __future__ import annotations
import hashlib
import os
import sqlite3

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(HERE, "data", "loc.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS strings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game        TEXT NOT NULL,
    source_file TEXT NOT NULL DEFAULT 'Game.locres',
    loc_index   INTEGER NOT NULL,
    namespace   TEXT,
    key         TEXT,
    refcount    INTEGER NOT NULL DEFAULT 0,
    source_lang TEXT NOT NULL DEFAULT 'en',
    source_text TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    UNIQUE(game, source_file, loc_index)
);
CREATE TABLE IF NOT EXISTS translations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    string_id   INTEGER NOT NULL REFERENCES strings(id) ON DELETE CASCADE,
    lang        TEXT NOT NULL,
    text        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'translated',  -- translated|reviewed|final|flagged
    reviewed    INTEGER NOT NULL DEFAULT 0,
    source_hash TEXT,
    translator  TEXT,
    comment     TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(string_id, lang)
);
CREATE TABLE IF NOT EXISTS glossary (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    game    TEXT,                 -- NULL = applies to every game
    lang    TEXT NOT NULL,
    term_en TEXT NOT NULL,
    term_tr TEXT NOT NULL,
    note    TEXT,
    UNIQUE(game, lang, term_en)
);
CREATE TABLE IF NOT EXISTS dex_cache (
    word    TEXT PRIMARY KEY,        -- looked-up word (lowercased)
    senses  TEXT NOT NULL,           -- cleaned definitions text (authoritative: dexonline/DEX)
    fetched TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_strings_game ON strings(game, refcount DESC);
CREATE INDEX IF NOT EXISTS ix_tr_lang ON translations(lang, status);
"""


def sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def connect(path: str = DEFAULT_DB) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    return con
