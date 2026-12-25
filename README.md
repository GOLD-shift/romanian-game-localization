# Romanian game localization tools

Scripts I wrote to translate games into Romanian as mods. This repository holds the code only, with no game files or game text.

- `locpipe/`: batch preparation, validation (tags, placeholders, length, character set), merging and packaging
- `lockit/`: a translation knowledge store, placeholder checks and dialogue handling for Unreal Engine games
- `locres_tool.py`: parser and writer for Unreal Engine `.locres` files

```
python lp.py validate <project> --all
python lp.py merge <project> out.json
```

The code grew around specific games, so expect to adapt it.
