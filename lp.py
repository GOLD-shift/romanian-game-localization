"""Entry point for locpipe that works with `python -I` (which ignores PYTHONPATH and the cwd).

  python -I -X utf8 lp.py validate    <project> <batch.todo.json> | --all
  python -I -X utf8 lp.py merge       <project> <out.json> [extra.json ...]
  python -I -X utf8 lp.py consistency <project> "term" ...
  python -I -X utf8 lp.py fix         <project> <fixes.json>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from locpipe.__main__ import main  # noqa: E402

if __name__ == "__main__":
    main()
