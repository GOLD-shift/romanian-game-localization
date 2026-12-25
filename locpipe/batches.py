"""Batch files, shared by every step.

  <name>.todo.json = {"meta": {...}, "lines": {key: {"en": ..., <any context the adapter adds>}}}
  <name>.done.json = {key: "translated text"}

make() takes lines already in reading order, grouped by the adapter (level, menu, quest ...);
the game decides grouping/context, locpipe only cuts and writes.
"""
import glob
import json
import os


def done_keys(bdir):
    keys = set()
    for p in glob.glob(os.path.join(bdir, "*.done.json")):
        keys |= set(json.load(open(p, encoding="utf-8")))
    return keys


def make(groups, bdir, size=150, meta=None):
    """groups: list of (group_name, [(key, {"en":..., ...}), ...]). Skips keys already done.
    Returns the written batch names."""
    os.makedirs(bdir, exist_ok=True)
    done = done_keys(bdir)
    written = []
    for name, lines in groups:
        todo = [(k, v) for k, v in lines if k not in done]
        chunks = [todo[i:i + size] for i in range(0, len(todo), size)]
        for i, chunk in enumerate(chunks):
            bname = name if len(chunks) == 1 else f"{name}_{i + 1:02d}"
            m = dict(meta or {}, group=name, part=i + 1, parts=len(chunks), n=len(chunk))
            json.dump({"meta": m, "lines": dict(chunk)},
                      open(os.path.join(bdir, bname + ".todo.json"), "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            written.append(bname)
    return written


def pairs(bdir):
    """Yield (batch_name, todo_lines, done) for every batch that has a .done.json."""
    for done in sorted(glob.glob(os.path.join(bdir, "*.done.json"))):
        name = os.path.basename(done)[:-len(".done.json")]
        t = json.load(open(done.replace(".done.json", ".todo.json"), encoding="utf-8"))["lines"]
        yield name, t, json.load(open(done, encoding="utf-8"))
