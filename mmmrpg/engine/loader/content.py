"""`Content`: everything a campaign directory loads to — the one boot
artifact the host, the simulator, the scripts and the tests all hold, and
what the cross-file validation, the hygiene warnings and `saves.restore`
take whole."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..model import Adventure, Campaign, Faction, Monster, Npc, Origin, Quest
from ..state import WorldState

from .hygiene import content_warnings


@dataclass
class Content:
    """A loaded campaign. Only `campaign` is required so a test can build
    the slice it needs; `load_content` always fills every part.

    `new_world` is how every entry point starts a fresh world from it, so
    adding a content type touches this class and its loader call, not every
    entry point in the repo. (The item registry rides on the campaign —
    `campaign.items` — because the campaign's shops and slots name it.)"""
    campaign: Campaign
    origins: dict[str, Origin] = field(default_factory=dict)
    adventures: dict[str, Adventure] = field(default_factory=dict)
    bestiary: dict[str, Monster] = field(default_factory=dict)
    npcs: dict[str, Npc] = field(default_factory=dict)
    quests: dict[str, Quest] = field(default_factory=dict)
    factions: dict[str, Faction] = field(default_factory=dict)

    def new_world(self, **kw) -> WorldState:
        """A fresh world over this content (`WorldState.new`); `kw` adds its
        options (`world_seed`) or overrides a part (`origins={}`: a world
        whose newcomers skip the origin flow)."""
        parts = {"origins": self.origins, "adventures": self.adventures,
                 "bestiary": self.bestiary, "npcs": self.npcs, "quests": self.quests,
                 "factions": self.factions}
        return WorldState.new(self.campaign, **{**parts, **kw})

    def warnings(self) -> list[str]:
        """The hygiene warnings (hygiene.content_warnings) for this content."""
        return content_warnings(self)
