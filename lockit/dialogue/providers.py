"""Generic CharacterProfileProvider implementations.

These are engine/game-agnostic mechanisms; the *data* they read is game-specific
(passed in via config), so the same providers serve any game. Compose them:
curated (author sheet) → structured (extracted) → inferred (model at build time);
each fills the Attrs it can and leaves the rest unknown, lowering confidence.
"""
from __future__ import annotations

from .contracts import CharacterProfileProvider
from .ir import CharacterProfile, Attr, Evidence, EvidenceKind


class CuratedProfileProvider(CharacterProfileProvider):
    """Fills profile Attrs from a human-authored character sheet.

    sheet = { "<name>": {"age":..,"occupation":..,"relationship":..,"tone":..,"notes":..}, ... }
    Only fills fields still unknown, so it composes after harder-evidence providers.
    """
    def __init__(self, sheet: dict):
        self.sheet = sheet or {}

    def enrich(self, profile, scene, reader, game_profile):
        row = self.sheet.get(profile.name)
        if not row:
            return profile
        for field_name in ("age", "occupation", "relationship", "tone", "notes"):
            cur = getattr(profile, field_name)
            if not cur.known and row.get(field_name):
                setattr(profile, field_name,
                        Attr(row[field_name], 0.95,
                             [Evidence(EvidenceKind.CURATED, f"sheet:{profile.name}",
                                       "authored character sheet")]))
        return profile
