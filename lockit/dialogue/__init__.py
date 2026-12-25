"""lockit.dialogue — engine-agnostic conversation reconstruction for localization.

Layers (top consumes only the layer directly below; nothing above the IR knows
the engine or game):

    localization engine  →  Scene IR  →  DialogueAdapter  →  ContainerReader
                                              ▲                     ▲
                                         GameProfile (per-game config binds both)

The IR (`ir.py`) is the contract. Adapters (`adapters/`) are the only
engine/game-specific code; `ue_pak` + `ue_dialogueplugin` are the first pair.
`store.py` persists Scenes to the DB and renders translator context cards.
Adding another engine = a new adapter that emits the same IR — no engine change.
"""
from .ir import (Scene, Line, Speaker, Role, CharacterProfile,
                 Attr, Evidence, EvidenceKind)
from .contracts import (ContainerReader, DialogueAdapter, GameProfile,
                        CharacterProfileProvider)

__all__ = ["Scene", "Line", "Speaker", "Role", "CharacterProfile", "Attr",
           "Evidence", "EvidenceKind", "ContainerReader", "DialogueAdapter",
           "GameProfile", "CharacterProfileProvider"]
