"""Authoritative Romanian word-sense lookup via dexonline.ro (DEX/DOOM online).

Used ONLY to disambiguate — not on every word. The CLI (`loc lookup`) caches results
in the DB so a word is fetched once, then reused offline. Keeps us honest: when a term
is ambiguous or domain-specific, verify the sense against a real dictionary instead of
guessing.
"""
from __future__ import annotations
import json
import re
import urllib.parse
import urllib.request

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean(html: str) -> str:
    return _WS.sub(" ", _TAG.sub("", html or "")).strip()


def fetch_senses(word: str, limit: int = 8, timeout: int = 15) -> list[str]:
    """Return up to `limit` distinct cleaned definition strings for `word` from dexonline.
    Raises urllib errors on network failure (caller decides how to handle offline)."""
    url = f"https://dexonline.ro/definitie/{urllib.parse.quote(word)}/json"
    req = urllib.request.Request(url, headers={"User-Agent": "lockit-loc/0.1"})
    data = json.load(urllib.request.urlopen(req, timeout=timeout))
    out: list[str] = []
    seen: set[str] = set()
    for d in data.get("definitions", []):
        txt = _clean(d.get("htmlRep") or d.get("internalRep") or "")
        if not txt:
            continue
        key = txt[:60].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(txt)
        if len(out) >= limit:
            break
    return out
