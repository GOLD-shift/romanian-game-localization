"""Merge every valid batch into one {key: text}. Invalid batches are refused (reported, not merged),
two batches translating the same key differently is a hard error. `extras` are earlier hand-made
files merged first; batches may override them."""
import json

from . import batches, romanian, validate


class Conflict(Exception):
    pass


def merge(bdir, cfg, extras=()):
    merged, origin = {}, {}
    for p in extras:
        for k, v in json.load(open(p, encoding="utf-8")).items():
            merged[k] = v; origin[k] = p
    extra_set = set(extras)
    refused = []
    for name, todo, done in batches.pairs(bdir):
        err, _ = validate.check(todo, done, cfg)
        if err:
            refused.append(name); continue
        for k, v in done.items():
            if cfg.tidy:
                v = romanian.tidy_punctuation(v, cfg.tag_rx)
            if k in merged and merged[k] != v and origin[k] not in extra_set:
                raise Conflict(f"conflict on {k!r}: {origin[k]} vs {name}")
            merged[k] = v; origin[k] = name
    return merged, refused


def write(merged, out):
    json.dump(merged, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
