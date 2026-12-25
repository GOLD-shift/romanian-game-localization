"""CLI. Run from anywhere; <project> is the game folder holding locpipe.json and batches/.

  python -I -X utf8 lp.py validate    <project> <batch.todo.json> [batch.done.json]
  python -I -X utf8 lp.py validate    <project> --all
  python -I -X utf8 lp.py merge       <project> <out.json> [extra.json ...]
  python -I -X utf8 lp.py consistency <project> "term" ["term" ...]
  python -I -X utf8 lp.py fix         <project> <fixes.json>

(use lp.py next to this package: `python -I` ignores PYTHONPATH and the cwd, so -m locpipe
 would not find the package.)
"""
import json
import os
import sys

from . import batches, config, merge, review, validate


def _validate_one(cfg, todo_p, done_p=None):
    done_p = done_p or todo_p.replace(".todo.json", ".done.json")
    t = json.load(open(todo_p, encoding="utf-8"))["lines"]
    d = json.load(open(done_p, encoding="utf-8"))
    err, warn = validate.check(t, d, cfg)
    validate.report(todo_p, len(t), err, warn)
    return not err


def main(argv=None):
    a = argv if argv is not None else sys.argv[1:]
    if len(a) < 2:
        sys.exit(__doc__)
    cmd, root = a[0], os.path.abspath(a[1])
    cfg = config.load(root)
    bdir = os.path.join(root, "batches")
    if cmd == "validate":
        if a[2] == "--all":
            ok = True
            for name, t, d in batches.pairs(bdir):
                err, warn = validate.check(t, d, cfg)
                validate.report(name, len(t), err, warn)
                ok &= not err
        else:
            ok = _validate_one(cfg, a[2], a[3] if len(a) > 3 else None)
        sys.exit(0 if ok else 1)
    if cmd == "merge":
        out, extras = a[2], a[3:]
        try:
            merged, refused = merge.merge(bdir, cfg, extras)
        except merge.Conflict as e:
            sys.exit(str(e))
        merge.write(merged, out)
        print(f"{out}: {len(merged)} traduceri; loturi respinse de validator: {refused or 'niciunul'}")
        sys.exit(1 if refused else 0)
    if cmd == "consistency":
        review.consistency(bdir, a[2:])
        return
    if cmd == "fix":
        review.apply_fixes(bdir, a[2])
        return
    sys.exit(__doc__)


if __name__ == "__main__":
    main()
