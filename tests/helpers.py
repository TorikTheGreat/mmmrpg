"""Shared test fixtures.

One place that knows how the content is laid out (world + bestiary +
adventures), so a change to the layout touches one file instead of ten —
and the few verbs every test speaks: `dm`, `ch`, `texts`, `pick`.
"""

import functools
import pickle
from dataclasses import replace
from pathlib import Path

from mmmrpg.engine.dispatch import handle_message
from mmmrpg.engine.interaction import option_number
from mmmrpg.engine.loader import Content, load_content
from mmmrpg.engine.message import Message
from mmmrpg.engine.reply import Reply
from mmmrpg.engine.state import WorldState, new_character

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content" / "demo"
CAMPAIGN = CONTENT / "campaign.toml"
ADVENTURE = "cripta_del_goblin"
HOOK_FLAG = "vio_el_robo"          # the flag this adventure's entry condition reads


@functools.cache
def _campaign_bytes() -> bytes:
    """The demo campaign, loaded once per session and kept pickled: hundreds
    of tests start a world, and parsing the TOML each time was most of the
    suite's time."""
    return pickle.dumps(load_content(CAMPAIGN))


def fresh_content() -> Content:
    """A private copy of the demo campaign — a test may tamper with it
    (content edited under a save, a planted defect) without the next test
    seeing the change."""
    return pickle.loads(_campaign_bytes())


def campaign_file(tmp_path: Path, text: str, name: str = "c.toml") -> Path:
    """`text` written as a campaign file in `tmp_path`, next to a copy of
    the demo's item registry (`items/`) — what its shops and slots name."""
    import shutil
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    if not (tmp_path / "items").exists():
        shutil.copytree(CONTENT / "items", tmp_path / "items")
    return path


def load_all():
    """The campaign, its adventures, the bestiary they place from, NPCs, quests."""
    c = fresh_content()
    return c.campaign, c.adventures, c.bestiary, c.npcs, c.quests, c.factions


def new_world(*, with_origins: bool = False, **kw) -> WorldState:
    """A fresh world over the demo campaign (origins only when asked for:
    without them a newcomer skips the origin flow)."""
    c = fresh_content()
    return c.new_world(**kw) if with_origins else c.new_world(origins={}, **kw)


def content_of(world: WorldState, **changed) -> Content:
    """The content `world` was built from, as `saves.restore` takes it —
    with `changed` parts swapped in (content edited while the save aged)."""
    return replace(Content(campaign=world.campaign, origins=world.origins,
                           adventures=world.adventures, bestiary=world.bestiary,
                           npcs=world.npcs, quests=world.quests, factions=world.factions),
                   **changed)


def with_char(world: WorldState, node: str = "J1", *, name: str = "Grognak",
              location: str | None = None, **stats):
    """Put a character in the world (in `location`, or the world's spawn)."""
    char = new_character(name, world.campaign.character_start, seed=1)
    char.location = location if location is not None else world.spawn_room
    for stat, value in stats.items():
        setattr(char, stat, value)
    world.characters[node] = char
    return char


def enter_adventure(world: WorldState, node: str = "J1", adventure: str = ADVENTURE, *,
                    at: str | None = None):
    """Earn the hook and be admitted — the normal way in, minus the prologue."""
    world.characters[node].flags.add(HOOK_FLAG)
    return world.admit(node, adventure, at=at)


def dm(world: WorldState, node: str, text: str, now: float = 0.0) -> list[Reply]:
    """`node` sends `text` to the DM by direct message."""
    return handle_message(world, Message(node, "dm", None, "DM", text), now)


def ch(world: WorldState, node: str, room: str, text: str, now: float = 0.0) -> list[Reply]:
    """`node` says `text` on the channel of `room`."""
    return handle_message(world, Message(node, "channel", room, None, text), now)


def attack(world: WorldState, node: str, room: str, target: str,
           now: float = 0.0) -> list[Reply]:
    """`node` attacks `target` on the channel of `room` (`!atacar`)."""
    return ch(world, node, room, f"!atacar {target}", now)


def texts(replies: list[Reply]) -> str:
    """Every reply's text, one per line — what the players read, to search in."""
    return "\n".join(r.text for r in replies)


def party_in_bodega(world: WorldState, chapter: str = "la_guarida",
                    nodes: tuple[str, ...] = ("J1", "J2")):
    """Players (named after their nodes, sure to hit and to kill) inside
    la_bodega_del_cuervo, at `chapter` — the stage for scenes and decisions."""
    from mmmrpg.engine import story
    for n in nodes:
        with_char(world, n, name=n, location="plaza", hit_chance=100, attack=100)
        world.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = world.running["la_bodega_del_cuervo"]
    if chapter != inst.current_chapter:
        story._enter_chapter(world, inst, chapter)
    return inst


def pick(world: WorldState, node: str, prefix: str, *, step: str | None = None):
    """Answer the open dialogue with the option whose text starts with
    `prefix` — by what the player reads, not by a number that shifts
    whenever content adds or gates an option. `step`, when given, is the
    step the dialogue must be on (it documents the path and checks it)."""
    if step is not None:
        on = world.pending[node].step
        assert on == step, f"{node} is on step {on!r}, not {step!r}"
    return dm(world, node, str(option_number(world, node, prefix)))


def ask_roque_about_the_thief(world: WorldState, node: str = "J1"):
    """Roque's rumor mill -> the crypt hook (raises `vio_el_robo`)."""
    dm(world, node, "hablar tabernero")
    pick(world, node, "¿Qué se cuenta?")
    return pick(world, node, "Lo del ladrón")
