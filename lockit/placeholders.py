# -*- coding: utf-8 -*-
"""placeholders — mask/unmask non-translatable spans around any MT model.

Pure translation models (e.g. TranslateGemma) normalise away anything they
don't recognise as prose: they DROP gender markers like %MALE_TO_MALE% and
even TRANSLATE variable names like {HeirName}. Both are game-breaking.

The fix is standard localization practice: before translating, replace every
protected span with an opaque sentinel the model leaves alone; after, restore
the exact original spans. This makes ANY model marker-safe, not just one.

Protected (verbatim — content is NEVER translated):
  - %NAMED%  gender/logic markers   (%MALE_TO_MALE%, %FEMALE_TO_MALE%, ...)
  - %s %d    printf tokens
  - {…}      engine variables       ({HeirName}, {NPCNAME}, {0})
  - <…>      markup tags

Stage directions *word* are handled separately (the word IS translated, only
the asterisks are kept) — see `wrap_asterisks`.

Sentinel choice: `{PHn}` — all-caps inside braces. Empirically MT models treat
this like a variable ({NPCNAME} survived verbatim in testing) and neither
translate nor reorder it. `verify_sentinel()` re-checks survival at runtime.

    masked, m = mask("Hi.%MALE_TO_MALE%")     # -> ("Hi.{PH0}", {...})
    ro = translate(masked)                      # model keeps {PH0}
    out = unmask(ro, m)                          # restores %MALE_TO_MALE%
"""
from __future__ import annotations
import re
from typing import Dict, List, Tuple

# Order matters: match the most specific / longest tokens first so a %NAMED%
# marker isn't half-eaten by the %s rule.
_PATTERNS: List[re.Pattern] = [
    re.compile(r"%[A-Za-z_][A-Za-z0-9_]*%"),   # %MALE_TO_MALE%, %PLAYER%
    re.compile(r"%[sd]"),                        # printf %s %d
    re.compile(r"\{[^{}]*\}"),                   # {HeirName}, {0}
    re.compile(r"<[^<>]+>"),                     # <b>, </i>, <br/>
]

# Sentinel is a bracket-free, digit-free, all-caps pseudo-acronym (QPHA, QPHB,
# … QPHAA). Bracketed/numeric sentinels fail with pure MT models: {PHn} both
# gets dropped and teaches the model to brace-wrap real numbers ("50" -> {50}).
# An opaque all-caps letter code reads as an ID/acronym and passes through
# untouched. Matching is case-insensitive (a model may lowercase it inline).
# Fixed 2-letter code (AA..ZZ = 676 slots, far more than any string needs) so
# adjacent sentinels like QPHAAQPHAB can't merge under a greedy match.
def _idx_to_letters(n: int) -> str:
    if not 0 <= n < 676:
        raise ValueError("too many placeholders in one string")
    return chr(ord("A") + n // 26) + chr(ord("A") + n % 26)


def _letters_to_idx(s: str) -> int:
    s = s.upper()
    return (ord(s[0]) - ord("A")) * 26 + (ord(s[1]) - ord("A"))


def _sentinel(n: int) -> str:
    return "QPH" + _idx_to_letters(n)


_SENTINEL_RE = re.compile(r"QPH([A-Za-z]{2})")


def mask(text: str) -> Tuple[str, Dict[str, str]]:
    """Replace protected spans with `{PHn}` sentinels.

    Returns (masked_text, mapping) where mapping[sentinel] = original span.
    Later patterns don't re-scan already-masked regions (the sentinel braces
    would otherwise be caught by the {…} rule), so we mask pattern-by-pattern
    over a growing set of taken spans.
    """
    mapping: Dict[str, str] = {}
    counter = 0

    # Collect all non-overlapping matches across every pattern, left to right,
    # honoring pattern priority for overlaps.
    taken: List[Tuple[int, int, str]] = []
    for pat in _PATTERNS:
        for mt in pat.finditer(text):
            s, e = mt.span()
            if any(not (e <= ts or s >= te) for ts, te, _ in taken):
                continue  # overlaps an already-claimed span
            taken.append((s, e, mt.group(0)))
    taken.sort()

    out: List[str] = []
    prev = 0
    for s, e, span in taken:
        out.append(text[prev:s])
        sent = _sentinel(counter)
        mapping[sent] = span
        out.append(sent)
        counter += 1
        prev = e
    out.append(text[prev:])
    return "".join(out), mapping


def unmask(text: str, mapping: Dict[str, str]) -> str:
    """Restore original spans, case-insensitively (a model may lowercase the
    sentinel inline)."""
    def repl(m: re.Match) -> str:
        return mapping.get(_sentinel(_letters_to_idx(m.group(1))), m.group(0))
    return _SENTINEL_RE.sub(repl, text)


def missing_sentinels(masked_out: str, mapping: Dict[str, str]) -> List[str]:
    """Sentinels that were in the mapping but are absent from the model output
    (i.e. the model dropped or mangled them). Empty list = all survived."""
    present = {_sentinel(_letters_to_idx(g)) for g in _SENTINEL_RE.findall(masked_out)}
    return [s for s in mapping if s not in present]


# --- gender from markers (Curator rule: recurring addressee-agreement errors) --
# %(FE)MALE_TO_(FE)MALE% = speaker_gender TO addressee_gender. Since mask() PEELS
# these markers, the model never sees them and defaults adjective agreement wrong
# ("răutăcioasă" for a male addressee). So we DERIVE the genders and inject them
# as plain context, and dedup accidental doubled markers.
_GENDER_RE = re.compile(r"%(MALE|FEMALE)_TO_(MALE|FEMALE)%")
_G = {"MALE": "bărbat", "FEMALE": "femeie"}


def gender_hint(text: str) -> str | None:
    """Plain-language speaker/addressee gender from a %X_TO_Y% marker, so the
    model can agree adjectives correctly even though the raw marker is masked."""
    m = _GENDER_RE.search(text or "")
    if not m:
        return None
    return (f"Gen vorbitor: {_G[m.group(1)]}. Gen adresat (persoana cu care vorbește, „tu”): "
            f"{_G[m.group(2)]}. Acordă adjectivele/participiile ȘI vocativele de alint după "
            f"aceste genuri (adresat bărbat → „supărat”, „dragul meu”; femeie → „supărată”, "
            f"„draga mea”; „honey/darling” → după genul adresatului).")


def dedup_markers(text: str) -> str:
    """Collapse consecutive identical %..% markers the model sometimes doubles."""
    return re.sub(r"(%[A-Za-z_][A-Za-z0-9_]*%)\1+", r"\1", text or "")


def wrap_asterisks(en: str, ro: str) -> str:
    """If the source is a single *stage direction* but the model dropped the
    asterisks, re-wrap the translated word. Conservative: only acts on the
    whole-string `*...*` case, leaving inline mixes to the validator."""
    if re.fullmatch(r"\*[^*]+\*", en.strip()) and not ro.strip().startswith("*"):
        return "*" + ro.strip().strip("*") + "*"
    return ro


# --- boundary placeholders ---------------------------------------------------
# Placeholders glued to the START or END of a line (gender markers like
# %MALE_TO_MALE%, but also {NPCNAME}, {Value}, <tag>) are routinely dropped by
# MT models — a dangling sentinel with no prose beside it looks like noise
# (proven: "{NPCNAME} died." -> "a murit."). So we don't send them to the model
# at all: peel them off, translate the middle, reattach verbatim. This is exact
# and position-safe because these tokens are display-invisible or atomic.
_TOKEN = r"(?:%[A-Za-z_][A-Za-z0-9_]*%|%[sd]|\{[^{}]*\}|<[^<>]+>)"
_PREFIX_RE = re.compile(r"^(" + r"(?:" + _TOKEN + r"\s*)+" + r")")
_SUFFIX_RE = re.compile(r"(" + r"(?:\s*" + _TOKEN + r")+" + r")$")


def peel_affixes(text: str) -> Tuple[str, str, str]:
    """Split leading/trailing runs of %MARKER% off the translatable core.
    Returns (prefix, core, suffix); prefix+core+suffix == text."""
    prefix = ""
    m = _PREFIX_RE.search(text)
    if m:
        prefix, text = m.group(1), text[m.end():]
    suffix = ""
    m = _SUFFIX_RE.search(text)
    if m:
        suffix, text = m.group(1), text[: m.start()]
    return prefix, text, suffix


def protect(text: str) -> Tuple[str, dict]:
    """Full pre-translation transform. Returns (send_to_model, ctx).
    If the core is empty (string is only markers) send_to_model is '' — the
    caller should skip the model and just call restore()."""
    prefix, core, suffix = peel_affixes(text)
    masked, mapping = mask(core)
    return masked, {"prefix": prefix, "suffix": suffix, "mapping": mapping,
                    "empty": not core.strip()}


def restore(model_out: str, ctx: dict) -> str:
    """Full post-translation transform: unmask inline sentinels, reattach the
    peeled boundary markers."""
    core = unmask(model_out, ctx["mapping"])
    return f"{ctx['prefix']}{core}{ctx['suffix']}"
