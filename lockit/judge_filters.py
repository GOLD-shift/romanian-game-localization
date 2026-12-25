"""judge_filters — deterministic net for KNOWN judge (gpt-oss:20b) false-positive
classes, so a documented recurring mistake never costs a Claude review again.

Each predicate encodes ONE knowledge/mistakes.md entry's structural trigger and is
conservative BY DESIGN: it only fires on the narrow, mechanically-recognizable
shape of that specific MIST case; every other line still escalates as before.
These are the same rules already added as prompt guardrails in tools/judge_ab.py —
this module is the safety net for when the judge model ignores the prompt anyway.

Auto-clears from here MUST be sampled by tools/teach.py's audit_sample() at an
ELEVATED rate (see pipeline.py wiring) until a filter's real-world precision is
proven — a filter that's wrong is a false approval, which is worse than an
unnecessary escalation.

Adding a new filter (the mechanism for "if Claude solves this twice, fix the
architecture"): document the recurring class in knowledge/mistakes.md, then add
one predicate function here and register it in _FILTERS.
"""
from __future__ import annotations
import re

_TREBUIE_SA_RE = re.compile(
    r"\b(trebuie|a trebuit|ar trebui|ar fi trebuit)\b[^.!?]{0,25}\bsă\b", re.I)
_TENSE_WORDS_RE = re.compile(r"\btimp\b|\btempo\b|\btense\b|\bconjug", re.I)
_GRAMMAR_CATS = ("grammar", "gramatică", "gramatica")

_NEG_IMPERATIVE_RE = re.compile(r"\bnu\s+([a-zăâîșț]+)", re.I)
_REFLEXIVE_PRONOUNS = {"mă", "te", "se", "ne", "vă", "îl", "o", "le", "îi"}
_INFINITIVE_END_RE = re.compile(r"(a|e|i|î)$", re.I)

_GENDER_NUMBER_WORDS_RE = re.compile(r"\bacord\b.{0,15}\bgen\b|\bgen\s*/\s*num[aă]r\b", re.I)
_NEUTER_PLURAL_RE = re.compile(r"\b\w+ele\b", re.I)


def _mist_022(en: str, ro: str, judge_category: str | None, judge_reason: str) -> bool:
    """trebuie/a trebuit/ar trebui + să + conjunctiv prezent — ALWAYS correct
    regardless of trebuie's own tense (the conjunctiv doesn't conjugate by tense
    in Romanian); the judge sometimes flags this as a tense mismatch.
    See knowledge/mistakes.md MIST-022."""
    if not _TREBUIE_SA_RE.search(ro or ""):
        return False
    cat = (judge_category or "").lower()
    return cat in _GRAMMAR_CATS or bool(_TENSE_WORDS_RE.search(judge_reason or ""))


def _mist_024(en: str, ro: str, judge_category: str | None, judge_reason: str) -> bool:
    """Negative imperative of a NON-reflexive verb uses the infinitive
    ('Nu fugi!', 'Nu face!') — correct, not a conjugation error. Reflexive
    truncated forms ('nu te du' instead of 'nu te duce') are a REAL error and
    must NEVER be auto-cleared — this only fires when no reflexive pronoun
    follows 'nu', which is exactly the always-safe case.
    See knowledge/mistakes.md MIST-024."""
    m = _NEG_IMPERATIVE_RE.search(ro or "")
    if not m:
        return False
    nxt = m.group(1).lower()
    if nxt in _REFLEXIVE_PRONOUNS:
        return False  # the genuinely error-prone case — must go to Claude
    if not _INFINITIVE_END_RE.search(nxt):
        return False
    cat = (judge_category or "").lower()
    return cat in _GRAMMAR_CATS or bool(re.search(r"conjug|imperativ", judge_reason or "", re.I))


def _mist_025(en: str, ro: str, judge_category: str | None, judge_reason: str) -> bool:
    """Romanian neuter-noun plurals take FEMININE adjective agreement
    ('animalele... ascunse', not 'ascunși') — the judge sometimes reads this as
    a gender/number mismatch. See knowledge/mistakes.md MIST-025."""
    if not _GENDER_NUMBER_WORDS_RE.search(judge_reason or ""):
        return False
    return bool(_NEUTER_PLURAL_RE.search(ro or ""))


_FILTERS = {
    "MIST-022": _mist_022,
    "MIST-024": _mist_024,
    "MIST-025": _mist_025,
}


def check(en: str, ro: str, judge_category: str | None, judge_reason: str) -> str | None:
    """Return the matched MIST id if this escalation is a KNOWN judge
    false-positive class, else None (never escalate-suppress on uncertainty)."""
    for mist_id, fn in _FILTERS.items():
        try:
            if fn(en, ro, judge_category, judge_reason):
                return mist_id
        except Exception:
            continue
    return None
