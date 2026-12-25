"""locpipe - shared game-translation pipeline (proven on Medieval Dynasty + Metro 2033 Redux).

Engine-agnostic flow, everything is plain JSON so any engine adapter can feed it:

  source strings ──> batches/<name>.todo.json   (make_batches: context per line)
  translator agent ─> batches/<name>.done.json  ({key: text})
  validate         ─> mechanical gate (tags, edge spaces, cedilla, charset, glossary, length)
  consistency      ─> how each batch rendered a term (spot divergent translations)
  fix              ─> reviewed corrections, scoped to one key, fail if they miss
  merge            ─> one translations.json (refuses invalid batches + conflicts)
  engine adapter   ─> game file (.locres, .lng, ...)  — lives with the game / in locpipe.engines
  package          ─> release zip: gate, BOM+CRLF texts, leak scan, re-read check

Per game: a `locpipe.json` next to the project (see config.py). Start with NEW_GAME.md.
"""
