"""Shared content fixtures.

One place that knows how the content is laid out (world + bestiary +
adventures), so a change to the layout touches one file instead of ten.
"""

from pathlib import Path

from engine.loader import load_content, load_origins
from engine.state import WorldState, new_character

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
CAMPAIGN = CONTENT / "campaign.toml"
ADVENTURE = "cripta_del_goblin"
HOOK_FLAG = "vio_el_robo"          # the flag this adventure's entry condition reads


def load_all():
    """The campaign, its adventures, the bestiary they place from, NPCs, quests."""
    c = load_content(CAMPAIGN)
    return c.campaign, c.adventures, c.bestiary, c.npcs, c.quests, c.factions


def new_world(*, with_origins: bool = False, **kw) -> WorldState:
    c = load_content(CAMPAIGN)
    origins = c.origins if with_origins else {}
    return WorldState.new(c.campaign, origins, **c.world_kwargs(), **kw)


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


def pick(world: WorldState, node: str, prefix: str):
    """Answer the open dialogue with the option whose text starts with
    `prefix` — by what the player reads, not by a number that shifts
    whenever content adds or gates an option."""
    from engine import interaction
    from engine.dispatch import handle_message
    from engine.message import Message
    p = world.pending[node]
    step = interaction._graph_of(world, p).steps[p.step]
    n = next(k for k, i in enumerate(p.shown, 1) if step.options[i].text.startswith(prefix))
    return handle_message(world, Message(node, "dm", None, "DM", str(n)), 0.0)


def ask_roque_about_the_thief(world: WorldState, node: str = "J1"):
    """Roque's rumor mill -> the crypt hook (raises `vio_el_robo`)."""
    from engine.dispatch import handle_message
    from engine.message import Message
    handle_message(world, Message(node, "dm", None, "DM", "hablar tabernero"), 0.0)
    pick(world, node, "¿Qué se cuenta?")
    return pick(world, node, "Lo del ladrón")
