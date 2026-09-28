"""`Content`: everything a campaign directory loads to — the one boot
artifact the host, the simulator, the scripts and the tests all hold, and
what the cross-file validation, the hygiene warnings and `saves.restore`
take whole."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model import Adventure, Campaign, Faction, Monster, Npc, Origin, Quest

from .hygiene import content_warnings


@dataclass
class Content:
    """A loaded campaign. Only `campaign` is required so a test can build
    the slice it needs; `load_content` always fills every part.

    `world_kwargs` feeds `WorldState.new(campaign, origins, **world_kwargs)`,
    so adding a content type (the planned item registry) touches this class
    and its loader call, not every entry point in the repo."""
    campaign: Campaign
    origins: dict[str, Origin] = field(default_factory=dict)
    adventures: dict[str, Adventure] = field(default_factory=dict)
    bestiary: dict[str, Monster] = field(default_factory=dict)
    npcs: dict[str, Npc] = field(default_factory=dict)
    quests: dict[str, Quest] = field(default_factory=dict)
    factions: dict[str, Faction] = field(default_factory=dict)

    def world_kwargs(self) -> dict:
        return {"adventures": self.adventures, "bestiary": self.bestiary,
                "npcs": self.npcs, "quests": self.quests, "factions": self.factions}

    def warnings(self) -> list[str]:
        """The hygiene warnings (hygiene.content_warnings) for this content."""
        return content_warnings(self)
