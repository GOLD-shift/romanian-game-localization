"""lockit — reusable localization toolkit for Unreal Engine .locres games.

Generic, game-agnostic. A game is just a row of config in db (game name) plus a
source Game_en.locres. Everything downstream (batching, translating, validating,
building) is shared. Add a second game by importing its locres — no code changes.
"""
__version__ = "0.1.0"
