"""The pluggable seams of the dialogue engine.

Three abstractions, each replaceable per engine/game without touching the
localization engine above the IR:

  ContainerReader        — how to list & read raw asset bytes from a game package
                           (UE pak, Unity bundle, Godot .pck, a plain folder…).
  DialogueAdapter        — how to turn those raw assets into engine-agnostic Scenes.
  CharacterProfileProvider — where character metadata (age/occupation/…) comes from.

A `GameProfile` carries the game-specific *configuration* (path conventions, key
patterns) so a new game that reuses an existing engine adapter needs config, not
code. Anything an adapter can't determine is returned as an `unknown` Attr, never
an exception — the engine degrades gracefully and lowers confidence.
"""
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

from .ir import Scene, CharacterProfile


@dataclass
class GameProfile:
    """Game-specific configuration threaded into otherwise-generic adapters."""
    game: str                                   # db game key, e.g. "medieval_dynasty"
    engine: str = ""                            # e.g. "ue4"
    # how to recognise dialogue assets within the container:
    dialogue_globs: list[str] = field(default_factory=list)
    # callback: asset path -> {"npc":..,"quest":..,"phase":..} (path convention).
    # Kept as config so the *convention* is per-game, not baked into the adapter.
    path_meta: Optional[Callable[[str], dict]] = None
    extra: dict = field(default_factory=dict)   # any adapter-specific knobs


class ContainerReader(ABC):
    """Reads raw bytes of named assets out of a game package."""

    @abstractmethod
    def list_paths(self) -> list[str]:
        """Every inner asset path in the container."""

    @abstractmethod
    def read(self, path: str) -> bytes:
        """Raw (decrypted, decompressed) bytes of one inner asset."""

    def find(self, *needles: str) -> list[str]:
        low = [n.lower() for n in needles]
        return [p for p in self.list_paths() if all(n in p.lower() for n in low)]


class DialogueAdapter(ABC):
    """Turns raw assets from a ContainerReader into engine-agnostic Scenes."""

    #: short id, e.g. "ue_dialogueplugin" — recorded on scenes for traceability.
    name: str = "abstract"

    @abstractmethod
    def scenes(self, reader: ContainerReader, profile: GameProfile) -> Iterator[Scene]:
        """Yield one Scene per dialogue asset the profile selects."""


class CharacterProfileProvider(ABC):
    """Supplies (or enriches) a CharacterProfile for a participant.

    Implementations: structured (extract from game data), curated (author sheet),
    inferred (model at build time). They compose — each fills Attrs it can and
    leaves the rest unknown, so a hybrid is just a list of providers."""

    @abstractmethod
    def enrich(self, profile: CharacterProfile, scene: Scene,
               reader: ContainerReader, game_profile: GameProfile) -> CharacterProfile:
        """Return the profile with any Attrs this provider can fill added."""


def compose_providers(profile: CharacterProfile, scene, reader, game_profile,
                      providers: list[CharacterProfileProvider]) -> CharacterProfile:
    """Run providers in order; earlier (harder) evidence wins over later."""
    for p in providers:
        profile = p.enrich(profile, scene, reader, game_profile)
    return profile
