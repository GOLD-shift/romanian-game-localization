"""Technical validation of a translation against its source string.

Pure functions, no I/O — reused by merge_batch, the `validate` CLI, and the
`validator` sub-agent. Checks only mechanics (placeholders, tags, whitespace,
quotes), never style/meaning (that is the `qa` agent's job).
"""
from __future__ import annotations
import re
from collections import Counter

# Token classes that MUST survive translation unchanged (count-sensitive).
_PATTERNS = [
    re.compile(r"%[A-Za-z0-9_]+%"),         # UE markers: %MALE_TO_MALE%, %PLAYER%
    re.compile(r"\{[^}]*\}"),               # brace tokens: {0}, {PlayerName}
    re.compile(r"%[0-9]*\$?[sdifxXu]"),     # printf: %s %d %1$s %02d ...
    re.compile(r"<[^<>\n]+>"),              # rich/xml tags: <b> </b> <img id=".."/>
    re.compile(r"\[[A-Za-z0-9_/]+\]"),      # bracket tags: [b] [/color]
]


def tokens(s: str) -> Counter:
    c: Counter = Counter()
    for pat in _PATTERNS:
        c.update(pat.findall(s))
    return c


def check(en: str, ro: str) -> list[tuple[str, str]]:
    """Return a list of (severity, message). severity in {'error','warn'}.
    'error' issues should block a merge; 'warn' issues are advisory."""
    issues: list[tuple[str, str]] = []

    te, tro = tokens(en), tokens(ro)
    missing = te - tro
    extra = tro - te
    if missing:
        issues.append(("error", f"placeholder(s) lost: {sorted(missing.elements())}"))
    if extra:
        issues.append(("error", f"placeholder(s) invented: {sorted(extra.elements())}"))

    if (en[:1].isspace() != ro[:1].isspace()) or (en[-1:].isspace() != ro[-1:].isspace()):
        issues.append(("warn", "leading/trailing whitespace differs from source"))

    if "  " in ro and "  " not in en:
        issues.append(("warn", "double space not present in source"))

    if ro.count('"') % 2 or ro.count('„') != ro.count('”'):
        issues.append(("warn", "unbalanced quotation marks"))

    if not ro.strip():
        issues.append(("error", "empty translation"))

    return issues


def is_blocking(issues: list[tuple[str, str]]) -> bool:
    return any(sev == "error" for sev, _ in issues)
