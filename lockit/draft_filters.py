"""draft_filters — deterministic net for KNOWN draft-model (translategemma) failure
classes on short/atypical strings, so a broken draft never slips to auto silently
just because the judge (or judge_filters) happened not to catch it.

Unlike judge_filters.py (suppresses a FALSE judge escalation), this module does the
OPPOSITE: it FORCES escalation the moment the draft's own output shows a known
breakdown signature — wrong script entirely, or English chatbot meta-commentary —
regardless of what the judge would have said, since the "translation" plainly isn't
one. Conservative by design: only fires on mechanically-recognizable breakdown
shapes, never on stylistic quality (that stays the judge's/Claude's job). Runs in
tools/pipeline.py's Stage 2 (deterministic, before the judge call), so a caught line
also saves a judge call.

See knowledge/mistakes.md MIST-028 (3 real instances in wave27: English meta-response
on a bare numeric string, Chinese output on "Bandit", fabricated unrelated English
dialogue on "Miscellaneous").
"""
from __future__ import annotations
import re

# Scripts that should never appear in an RO translation — the draft switched
# language entirely instead of translating. Ranges given as \uXXXX (not literal
# glyphs) so this is safe regardless of terminal/source encoding: CJK Unified
# Ideographs, Hiragana+Katakana, Hangul Syllables, Arabic, Cyrillic.
_NON_LATIN_RE = re.compile(
    "[一-鿿぀-ヿ가-힣؀-ۿЀ-ӿ]")

# English chatbot/meta-response boilerplate — never a legitimate RO translation,
# regardless of content.
_META_PHRASES = (
    "i'm ready", "i am ready", "please provide", "i will follow",
    "as an ai", "as a language model", "i cannot translate", "i can't translate",
    "here is the translation", "here's the translation", "sure, here",
    "i don't have enough context to", "instructions and guidelines",
    "i'm sorry, but", "i'm unable to",
)
_META_RE = re.compile("|".join(re.escape(p) for p in _META_PHRASES), re.I)

# Fallback net for fabricated English prose that ISN'T meta-commentary (e.g. a
# hallucinated dialogue line unrelated to the source, wave27 loc 3522
# "Miscellaneous" -> "Well, I suppose we can help you with that."): count common
# English function words. 'are' is deliberately EXCLUDED — it's also a common,
# ordinary Romanian word ("el are" = "he has"), so including it would risk a
# false positive on genuine Romanian text; every other word below has no
# Romanian-word collision.
_EN_STOPWORDS = frozenset((
    "the", "you", "your", "and", "with", "that", "this", "for", "was", "were",
    "have", "has", "will", "our", "we", "well", "suppose", "help", "can",
    "could", "should", "would", "please", "provide", "translate", "here",
    "sure", "okay", "ready",
))
_WORD_RE = re.compile(r"[A-Za-z']+")


def _mist_028(en: str, ro: str) -> bool:
    """Draft breaks character on short/atypical strings: outputs a wrong script
    entirely, English chatbot meta-commentary, or (fallback) fabricated English
    prose with >=3 distinct English function words — never a legitimate RO
    translation. See knowledge/mistakes.md MIST-028."""
    if not ro:
        return False
    if _NON_LATIN_RE.search(ro):
        return True
    if _META_RE.search(ro):
        return True
    words = {w.lower() for w in _WORD_RE.findall(ro)}
    return len(words & _EN_STOPWORDS) >= 3


_FILTERS = {
    "MIST-028": _mist_028,
}


def check(en: str, ro: str) -> str | None:
    """Return the matched MIST id if the draft's RO output shows a KNOWN
    breakdown signature, else None (never force-escalate on uncertainty)."""
    for mist_id, fn in _FILTERS.items():
        try:
            if fn(en, ro):
                return mist_id
        except Exception:
            continue
    return None
