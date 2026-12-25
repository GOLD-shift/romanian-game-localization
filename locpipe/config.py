"""Per-game settings, read from <project>/locpipe.json.

{
  "game": "Metro 2033 Redux",
  "tags": "<[^<>]*>",                 # regex for markup that must survive 1:1 (multiset compare)
  "charset": {"json": "stable_us.json", "key": "charset", "skip": 2, "extra": "ăĂșȘțȚ"},
                                      # chars the game font can draw; omit = no limit (e.g. UE fonts)
  "forbid": {"\\bHanza\\b": "Hansa"}, # glossary: regex in RO -> what to use instead (warning)
  "length": {"min_en": 20, "lo": 0.6, "hi": 1.9},
  "tidy_punctuation": true
}
"""
import json
import os
import re
from dataclasses import dataclass, field


@dataclass
class Config:
    root: str
    game: str = ""
    tag_rx: "re.Pattern | None" = None
    charset: "set | None" = None
    forbid: dict = field(default_factory=dict)
    min_en: int = 20
    lo: float = 0.6
    hi: float = 1.9
    tidy: bool = True


def load(root):
    p = os.path.join(root, "locpipe.json")
    raw = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
    c = Config(root=root, game=raw.get("game", ""))
    if raw.get("tags"):
        c.tag_rx = re.compile(raw["tags"])
    cs = raw.get("charset")
    if cs:
        chars = json.load(open(os.path.join(root, cs["json"]), encoding="utf-8"))[cs.get("key", "charset")]
        c.charset = set(chars[cs.get("skip", 0):]) | set(cs.get("extra", ""))
    c.forbid = raw.get("forbid", {})
    ln = raw.get("length", {})
    c.min_en, c.lo, c.hi = ln.get("min_en", 20), ln.get("lo", 0.6), ln.get("hi", 1.9)
    c.tidy = raw.get("tidy_punctuation", True)
    return c
