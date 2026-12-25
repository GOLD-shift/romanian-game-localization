"""taxonomy — the ONE canonical escalation-reason list for review_findings.category
and the judge's own category word, so category counts are comparable across waves
instead of free text (Grammar/grammar/gramatică all meaning the same thing, or a
category value silently doubling as a status like 'confirmed'/'no_change').

Enforced at write time by tools/teach.py's merge() — the single place
review_findings rows get created. Everything downstream (tools/stats.py's
reviewer-disagreement / false-escalation metrics) depends on this being clean.
"""
from __future__ import annotations
import re

CATEGORIES = (
    "Context Missing",
    "Glossary Missing",
    "Dialogue Ambiguity",
    "Grammar",
    "Naturalness",
    "Register",
    "Formatting",
    "Placeholder",
    "Gender",
    "Culture",
    "Quest Knowledge",
    "NPC Knowledge",
    "Relationship Knowledge",
    "Terminology",
    "Punctuation",
)

# verdict values (replace category-as-status misuse like 'confirmed'/'no_change')
VERDICTS = ("CONFIRMED", "NO_ISSUE")

# Free-text variants seen in review_findings/error_types.md/the judge's own RO
# rubric words -> canonical CATEGORIES entry. Keys are lowercased.
_ALIASES = {
    "grammar": "Grammar", "gramatică": "Grammar", "gramatica": "Grammar", "number": "Grammar",
    "naturalness": "Naturalness", "naturalețe": "Naturalness", "naturalete": "Naturalness",
    "style": "Naturalness", "scene": "Naturalness", "awkward": "Naturalness",
    "context": "Dialogue Ambiguity", "sens": "Dialogue Ambiguity",
    "terminology": "Terminology", "term": "Terminology", "termen": "Terminology",
    "termen/ortografie": "Terminology", "term/ortografie": "Terminology",
    "register": "Register", "ton": "Register", "ton/registru": "Register",
    "gender": "Gender",
    "relationship": "Relationship Knowledge",
    "dialogue cue": "Formatting",
    "punctuation": "Punctuation", "ortografie": "Punctuation",
    "placeholder": "Placeholder", "marcaje": "Placeholder",
}

# category-as-status misuse found in review_findings — these recorded a JUDGE
# FALSE ESCALATION (draft was already fine), not a real error type. Route to
# verdict=NO_ISSUE instead of inventing a category for them.
NO_ISSUE_ALIASES = {"confirmed", "no_change", "needs_context"}


def normalize_category(raw: str | None) -> str | None:
    """Map free text (an old DB value or the judge's raw rubric word) onto the
    canonical CATEGORIES list. Returns None if raw is falsy, means NO_ISSUE (caller
    should check that separately via NO_ISSUE_ALIASES), or is genuinely unmappable —
    callers decide the fallback; this never silently invents a category."""
    if not raw:
        return None
    raw = raw.strip()
    if raw in CATEGORIES:
        return raw
    low = raw.lower()
    if low in NO_ISSUE_ALIASES:
        return None
    return _ALIASES.get(low)


def normalize_verdict(raw: str | None) -> str | None:
    if not raw:
        return None
    up = raw.strip().upper()
    return up if up in VERDICTS else None


def map_judge_category(raw_problem_line: str) -> str | None:
    """Extract + normalize the category word from a judge PROBLEM line, e.g.
    'PROBLEM: GRAMATICĂ — motiv...' -> 'Grammar'. judge_ab.py's _PROMPT asks the
    model to answer exactly in this 'PROBLEM: <categorie> — <motiv>' shape."""
    if not raw_problem_line:
        return None
    head = raw_problem_line.split("PROBLEM", 1)[-1].lstrip(": —–").strip()
    # the judge (gpt-oss:20b) inconsistently emits em dash (—), en dash (–), or
    # ASCII hyphen (-) as its own separator — split on whichever appears first
    word = re.split(r"[—–-]", head, 1)[0].strip()
    return normalize_category(word)
