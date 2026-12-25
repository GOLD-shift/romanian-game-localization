"""Scene IR — the engine-agnostic contract for reconstructed dialogue.

This is the seam of the localization engine. NOTHING game- or engine-specific
belongs here: no pak, no DialoguePlugin, no quest-datatable, no title names.
Adapters (below the IR) produce these objects; the localization engine (above
the IR) consumes them and never learns what game or engine sits underneath.

Every derived fact is an `Attr`: a value plus a confidence plus the `Evidence`
it was drawn from. That makes provenance uniform across the whole pipeline — a
strange translation months later can be traced to exactly what the agent saw,
and Scene confidence is just an aggregate over its attributes' confidences.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class EvidenceKind(str, Enum):
    """Where a fact came from — ranked loosely from hardest to softest."""
    STRUCTURED = "structured"   # read verbatim from game data (a bool, a datatable cell)
    PATH = "path"               # inferred from an asset path / filename convention
    LINE = "line"               # drawn from one or more scene lines (by seq)
    CROSSREF = "crossref"       # joined from another asset (quest table, npc table)
    INFERRED = "inferred"       # produced by a model at build time (tone, mood, summary)
    CURATED = "curated"         # authored by a human once (character sheet)


@dataclass(frozen=True)
class Evidence:
    """A single provenance pointer for a fact."""
    kind: EvidenceKind
    ref: str                    # e.g. "isPlayer", "Part8", "14,15,18", "DT_NPCs:Alwin"
    detail: str = ""            # optional human-readable note

    def __str__(self) -> str:
        base = f"{self.kind.value}:{self.ref}"
        return f"{base} ({self.detail})" if self.detail else base


@dataclass
class Attr:
    """An attributed value: what it is, how sure we are, and why.

    `value=None` with low confidence means "unknown / not detected" — the engine
    degrades gracefully (an empty field lowers Scene confidence, never crashes).
    """
    value: Any = None
    confidence: float = 0.0            # 0..1
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def known(self) -> bool:
        return self.value is not None and self.confidence > 0.0

    @classmethod
    def unknown(cls, why: str = "") -> "Attr":
        ev = [Evidence(EvidenceKind.INFERRED, "none", why)] if why else []
        return cls(value=None, confidence=0.0, evidence=ev)


class Role(str, Enum):
    NPC = "npc"
    PLAYER = "player"
    SYSTEM = "system"          # narration / stage directions / [End dialogue]


@dataclass
class Speaker:
    """Who utters a line. `role` is usually structural (certain); `name` may be
    an Attr because in multi-participant scenes *which* NPC can be uncertain."""
    role: Role
    name: Attr = field(default_factory=Attr.unknown)


@dataclass
class Line:
    """One utterance / node in a scene."""
    seq: int                              # position in the reconstructed order
    speaker: Speaker
    text: str                             # source-language text, verbatim (tokens kept)
    node_id: Optional[int] = None         # adapter-native node id (for traceability)
    key: Optional[str] = None             # localization key recovered from the asset
    links: list[int] = field(default_factory=list)   # child node ids (graph edges)
    is_choice: bool = False               # this line is one of several player options
    is_exit: bool = False
    # binding to the translation DB, filled by the store (kept out of the adapter):
    string_id: Optional[int] = None
    loc_index: Optional[int] = None


@dataclass
class CharacterProfile:
    """Everything the Translator Context Card needs about a participant.

    Each field is an Attr, so its source (structured/curated/inferred) and
    confidence travel with it. A ProfileProvider fills whatever it can; the rest
    stays `unknown` and simply lowers confidence."""
    name: str
    age: Attr = field(default_factory=Attr.unknown)
    occupation: Attr = field(default_factory=Attr.unknown)
    relationship: Attr = field(default_factory=Attr.unknown)   # to the player
    tone: Attr = field(default_factory=Attr.unknown)
    notes: Attr = field(default_factory=Attr.unknown)


@dataclass
class Scene:
    """A reconstructed conversation — the unit the translator localizes.

    Field names are deliberately generic. `quest`/`phase` are just labels; a game
    with no quests leaves them unknown. `container` / `source_ref` locate the
    origin for traceability without leaking the engine's schema."""
    source_ref: str                       # opaque origin id (adapter's to interpret)
    lines: list[Line]
    participants: list[str] = field(default_factory=list)
    npc: Attr = field(default_factory=Attr.unknown)     # primary non-player speaker
    quest: Attr = field(default_factory=Attr.unknown)
    phase: Attr = field(default_factory=Attr.unknown)
    # engine-produced, consumed by the Context Card / translator:
    summary: Attr = field(default_factory=Attr.unknown)     # auto scene summary
    mood: Attr = field(default_factory=Attr.unknown)
    goal: Attr = field(default_factory=Attr.unknown)
    profiles: dict[str, CharacterProfile] = field(default_factory=dict)

    def confidence(self) -> Attr:
        """Aggregate scene confidence with the evidence of what was/wasn't detected."""
        checks = {
            "order": all(l.seq is not None for l in self.lines),
            "speaker": all(l.speaker.role is not None for l in self.lines),
            "npc": self.npc.known,
            "quest": self.quest.known,
            "branches": any(l.is_choice for l in self.lines) or len(self.lines) <= 2,
            "db_join": all(l.string_id is not None for l in self.lines if l.text.strip()),
        }
        score = sum(1 for ok in checks.values() if ok) / len(checks)
        ev = [Evidence(EvidenceKind.LINE if k in ("order", "speaker", "branches", "db_join")
                       else EvidenceKind.CROSSREF, k,
                       "detected" if ok else "missing")
              for k, ok in checks.items()]
        return Attr(value=round(score, 2), confidence=round(score, 2), evidence=ev)
