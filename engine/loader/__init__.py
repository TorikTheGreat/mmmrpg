"""Loading a campaign: TOML in, validated content out.

The rule: validate on load and fail with a readable `ContentError` (naming
the file and field) instead of blowing up mid-game. The pipeline, in order:

    fields        reading TOML values (required keys, lists that are lists,
                  numbers coerced, effects asked of the real parser)
    campaign, adventures, people, quests
                  parse each kind of file, checking what one file can check
    interactions  the one graph shape (origins, prologues, NPC talk, parleys)
    stances       creature and raid stance rules
    validate      what needs several files at once (a placement names a real
                  NPC, an ending a real adventure...)
    hygiene       warnings: what will probably go wrong in play (a flag read
                  but never raised, a message over the packet budget...)
    content       `Content`, the bundle all of it loads into

`load_content` is the one entry point every caller uses — the host, the
simulator, the scripts, the tests — so none can assemble content its own way.
"""

from __future__ import annotations

from pathlib import Path

from .adventures import _validate_adventure, load_adventure, load_adventures, load_bestiary
from .campaign import _validate_campaign, load_campaign
from .content import Content
from .hygiene import content_warnings
from .interactions import _validate_interaction
from .people import (
    load_faction, load_factions, load_npc, load_npcs, load_origin, load_origins,
)
from .quests import load_quest, load_quests
from .validate import validate_content

# The package's face: loaders per file kind, the cross-file validation and
# the hygiene warnings; `load_content` wraps them all. (The underscored
# validators are exported for the content-validation tests.)
__all__ = [
    "Content", "content_warnings", "load_adventure", "load_adventures", "load_bestiary",
    "load_campaign", "load_content", "load_faction", "load_factions", "load_npc", "load_npcs",
    "load_origin", "load_origins", "load_quest", "load_quests", "validate_content",
    "_validate_adventure", "_validate_campaign", "_validate_interaction",
]


def load_content(campaign_path, *, validate: bool = True) -> Content:
    """Load a whole campaign directory (the file plus its sibling folders).

    THE boot sequence — every entry point (host, sim, scripts, tests) calls
    this instead of hand-assembling the seven loaders, so none can drift."""
    campaign_path = Path(campaign_path)
    directory = campaign_path.parent
    campaign = load_campaign(campaign_path)
    bestiary = load_bestiary(directory / "bestiary")
    adventures = load_adventures(directory / "adventures", bestiary)
    origins = load_origins(directory / "origins")
    npcs = load_npcs(directory / "npcs")
    quests = load_quests(directory / "quests")
    factions = load_factions(directory / "factions")
    loaded = Content(campaign=campaign, origins=origins, adventures=adventures,
                     bestiary=bestiary, npcs=npcs, quests=quests, factions=factions)
    if validate:
        validate_content(loaded)
    return loaded
