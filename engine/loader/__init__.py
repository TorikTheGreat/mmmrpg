"""Loading a campaign: TOML in, validated content out.

The rule: validate on load and fail with a readable `ContentError` (naming
the file and field) instead of blowing up mid-game. The pipeline, in order:

    fields        reading TOML values, strictly (lists are lists, ints are ints)
    campaign, adventures, people, quests
                  parse each kind of file, checking what one file can check
    interactions  the one graph shape (origins, prologues, NPC talk, parleys)
    stances       creature and raid stance rules
    validate      what needs several files at once (a placement names a real
                  NPC, an ending a real adventure...)
    hygiene       warnings: what will probably go wrong in play (a flag read
                  but never raised, a message over the packet budget...)

`load_content` is the one entry point every caller uses — the host, the
simulator, the scripts, the tests — so none can assemble content its own way.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..model import Adventure, Campaign, Faction, Monster, Npc, Origin, Quest

from .adventures import _validate_adventure, load_adventure, load_adventures, load_bestiary
from .campaign import _validate_campaign, load_campaign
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


@dataclass


class Content:
    """Everything a campaign directory loads to — the one boot artifact.

    `world_kwargs` feeds `WorldState.new(campaign, origins, **world_kwargs)`
    and `store.restore(...)` alike, so adding a content type (the planned
    item registry) touches this class and its loader call, not every entry
    point in the repo."""
    campaign: Campaign
    origins: dict[str, Origin]
    adventures: dict[str, Adventure]
    bestiary: dict[str, Monster]
    npcs: dict[str, Npc]
    quests: dict[str, Quest]
    factions: dict[str, Faction]

    def world_kwargs(self) -> dict:
        return {"adventures": self.adventures, "bestiary": self.bestiary,
                "npcs": self.npcs, "quests": self.quests, "factions": self.factions}

    def warnings(self) -> list[str]:
        return content_warnings(self.campaign, self.adventures, self.npcs,
                                self.origins, self.quests, self.factions)


def load_content(campaign_path, *, validate: bool = True) -> Content:
    """Load a whole campaign directory (the file plus its sibling folders).

    THE boot sequence — every entry point (host, sim, scripts, tests) calls
    this instead of hand-assembling the seven loaders, so none can drift."""
    campaign_path = Path(campaign_path)
    content = campaign_path.parent
    campaign = load_campaign(campaign_path)
    bestiary = load_bestiary(content / "bestiary")
    adventures = load_adventures(content / "adventures", bestiary)
    origins = load_origins(content / "origins")
    npcs = load_npcs(content / "npcs")
    quests = load_quests(content / "quests")
    factions = load_factions(content / "factions")
    if validate:
        validate_content(campaign, adventures, npcs, origins, quests, factions)
    return Content(campaign=campaign, origins=origins, adventures=adventures,
                   bestiary=bestiary, npcs=npcs, quests=quests, factions=factions)
