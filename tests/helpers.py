"""Shared content fixtures.

One place that knows how the content is laid out (world + bestiary +
adventures), so a change to the layout touches one file instead of ten.
"""

from pathlib import Path

from engine.loader import (
    load_adventures, load_bestiary, load_campaign, load_factions, load_npcs,
    load_origins, load_quests, validate_content,
)
from engine.state import WorldState, new_character

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
CAMPAIGN = CONTENT / "campaign.toml"
ADVENTURE = "cripta_del_goblin"
HOOK_FLAG = "vio_el_robo"          # the flag this adventure's entry condition reads


def load_all():
    """The campaign, its adventures, the bestiary they place from, NPCs, quests."""
    campaign = load_campaign(CAMPAIGN)
    bestiary = load_bestiary(CONTENT / "bestiary")
    adventures = load_adventures(CONTENT / "adventures", bestiary)
    npcs = load_npcs(CONTENT / "npcs")
    quests = load_quests(CONTENT / "quests")
    factions = load_factions(CONTENT / "factions")
    validate_content(campaign, adventures, npcs, load_origins(CONTENT / "origins"),
                     quests, factions)
    return campaign, adventures, bestiary, npcs, quests, factions


def new_world(*, with_origins: bool = False, **kw) -> WorldState:
    campaign, adventures, bestiary, npcs, quests, factions = load_all()
    origins = load_origins(CONTENT / "origins") if with_origins else {}
    return WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                          npcs=npcs, quests=quests, factions=factions, **kw)


def with_char(world: WorldState, node: str = "J1", *, name: str = "Grognak",
              location: str | None = None, **stats):
    """Put a character in the world (in `location`, or the world's spawn)."""
    char = new_character(name, world.campaign.character_start, seed=1)
    char.location = location if location is not None else world.spawn
    for stat, value in stats.items():
        setattr(char, stat, value)
    world.characters[node] = char
    return char


def enter_adventure(world: WorldState, node: str = "J1", adventure: str = ADVENTURE, *,
                    at: str | None = None):
    """Earn the hook and be admitted — the normal way in, minus the prologue."""
    world.characters[node].flags.add(HOOK_FLAG)
    return world.admit(node, adventure, at=at)
