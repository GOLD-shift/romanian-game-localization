"""Mechanical gate for one batch: todo vs done. No style judgement (that's the reviewer agent).

ERROR (batch is refused by merge): missing / extra key, empty text, different tag multiset,
different edge whitespace, cedilla ş/ţ, a character the game font cannot draw.
warn: glossary-forbidden form, suspicious length ratio.
"""
import collections
import re

from . import romanian


def check(todo_lines, done, cfg):
    err, warn = [], []
    for k in set(todo_lines) - set(done):
        err.append((k, "lipsește din done"))
    for k in set(done) - set(todo_lines):
        err.append((k, "cheie în plus"))
    for k in todo_lines.keys() & done.keys():
        en, ro = todo_lines[k]["en"], done[k]
        if not isinstance(ro, str) or not ro.strip():
            err.append((k, "gol")); continue
        if cfg.tag_rx is not None:
            a, b = cfg.tag_rx.findall(en), cfg.tag_rx.findall(ro)
            if collections.Counter(a) != collections.Counter(b):
                err.append((k, f"etichete diferite: {a} -> {b}"))
        if (en[:len(en) - len(en.lstrip())], en[len(en.rstrip()):]) != (ro[:len(ro) - len(ro.lstrip())], ro[len(ro.rstrip()):]):
            err.append((k, "spații la margini diferite"))
        if romanian.has_cedilla(ro):
            err.append((k, "SEDILĂ (ş/ţ) — folosește ș/ț cu virgulă"))
        elif cfg.charset is not None:
            bad = sorted({c for c in ro if c not in cfg.charset})
            if bad:
                err.append((k, f"caractere fără glifă: {bad}"))
        for rx, fix in cfg.forbid.items():
            if fix and re.search(rx, ro):
                warn.append((k, f"glosar: {rx} -> {fix}"))
        if len(en) > cfg.min_en and not (cfg.lo <= len(ro) / len(en) <= cfg.hi):
            warn.append((k, f"lungime suspectă {len(en)}->{len(ro)}"))
    return err, warn


def report(name, n, err, warn):
    for k, m in err:
        print("ERROR", k, "|", m)
    for k, m in warn:
        print("warn ", k, "|", m)
    print(f"{name}: {n} chei, {len(err)} erori, {len(warn)} avertismente")
