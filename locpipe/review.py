"""Review helpers: cross-batch consistency and scoped corrections.

consistency(): for each EN term, every (batch, key, EN, RO) whose EN matches, so different
agents' renderings of the same term stand out (Metro wave 1: roadblock x3, snouts x2 ...).

apply_fixes(): fixes file = JSON list of [batch, key_or_key_suffix, old, new]; old="*" replaces
the whole text. Fails loudly if a key or substring isn't found, so a fix can never silently miss.
Key suffix = last path segment after `sep` (Metro keys look like 2033\\voices\\l00\\x).
"""
import json
import os
import re

from . import batches


def consistency(bdir, terms, sep="\\"):
    rows = [(name, k, todo[k]["en"], ro) for name, todo, done in batches.pairs(bdir) for k, ro in done.items()]
    for term in terms:
        rx = re.compile(term, re.I)
        hits = [r for r in rows if rx.search(r[2])]
        print(f"== {term}  ({len(hits)})")
        for b, k, en, ro in hits:
            m = rx.search(en)
            a = max(0, m.start() - 40)
            print(f"  [{b}] {k.split(sep)[-1]}: {en[a:m.end() + 40].strip()!r}\n      -> {ro[:160].strip()!r}")


def apply_fixes(bdir, fixes_path, sep="\\"):
    cache = {}
    for batch, suffix, old, new in json.load(open(fixes_path, encoding="utf-8")):
        p = os.path.join(bdir, batch + ".done.json")
        d = cache.setdefault(p, json.load(open(p, encoding="utf-8")))
        ks = [k for k in d if k.split(sep)[-1] == suffix or k == suffix]
        assert len(ks) == 1, f"{batch}: key {suffix!r} matched {len(ks)}"
        k = ks[0]
        if old == "*":
            d[k] = new
        else:
            assert old in d[k], f"{batch}/{suffix}: {old!r} not in {d[k]!r}"
            d[k] = d[k].replace(old, new)
        print(f"ok {batch}/{suffix}")
    for p, d in cache.items():
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
