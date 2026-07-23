"""CONTENT structures (campaign / origin config).

This is the *schema*: the fixed shape the engine understands. Concrete
values live in the TOML files; runtime state (Character, occupancy, turns,
pending interactions) is defined elsewhere.

Every class here is plain data loaded by `loader.py`; there is no behavior.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Numeric character stats — the single source of truth shared by the schema,
# the loader's validation, and the runtime effect system.
STATS = ("max_hp", "gold", "attack", "hit_chance")


# --- Campaign ----------------------------------------------------------

@dataclass
class Location:
    """A place in the world. A location *is* a shared channel: the players
    present there hear and coordinate with each other. `id` is the machine
    key; `name`/`description` are shown to players."""
    id: str
    name: str
    description: str = ""


@dataclass
class Edge:
    """An edge of the story graph: which chapter it jumps to and under what
    conditions (a list means AND)."""
    to: str
    conditions: list[str] = field(default_factory=list)


@dataclass
class Encounter:
    """A monster *placed* somewhere in a chapter. Definition and placement are
    separate concerns: what a goblin **is** lives in the bestiary (reusable
    across adventures), where one **stands** lives here.

    `on_death` is the instance flag the engine raises when this creature dies.
    The engine reports the mechanical event; the content decides what it *means*
    — which is what lets an adventure end in something other than a battle."""
    monster: str
    location: str
    on_death: str = ""


@dataclass
class Chapter:
    """A story node. Declares the locations active during this chapter, what is
    placed in them, and the edges out of it. `terminal` marks an ending."""
    id: str
    title: str
    description: str = ""
    locations: list[str] = field(default_factory=list)
    paths: list[Edge] = field(default_factory=list)
    encounters: list[Encounter] = field(default_factory=list)
    terminal: bool = False
    return_to: str = ""
    #  On an ending, the world room this outcome drops its members into — so victory
    #  can leave them in the plaza as heroes and defeat can dump them in the tavern.
    #  Empty (or not a world room) means each returns to where they entered from.


@dataclass
class ShopItem:
    """An item for sale. `stock` is the initial quantity (None = unlimited);
    the live count is runtime state. `props` holds the remaining
    item-specific fields (e.g. `damage` for a weapon, `heal` for a potion)."""
    id: str
    name: str
    price: int
    stock: int | None = None      # None = unlimited
    props: dict = field(default_factory=dict)


@dataclass
class Shop:
    """A shop, bound to a single location."""
    location: str
    items: list[ShopItem] = field(default_factory=list)

    def by_id(self) -> dict[str, ShopItem]:
        """Items indexed by id — the single source for item lookups."""
        return {it.id: it for it in self.items}


@dataclass
class Monster:
    """What a creature **is** — its combat definition. Reusable across
    adventures: the bestiary says a goblin has 10 hp, an adventure's
    `Encounter` says where one stands. Swapping the bestiary reskins a setting
    without touching the stories told in it."""
    id: str
    name: str
    hp: int
    damage: int
    hit_chance: int
    loot_gold: int = 0
    description: str = ""


@dataclass
class CharacterStart:
    """The campaign's starting values: base stats shared by every character,
    plus a fallback description used when the player doesn't write their own.
    Per-player data (name, current hp, inventory…) is not here — it lives in
    runtime state."""
    max_hp: int
    gold: int
    attack: int
    hit_chance: int
    default_description: str = ""


@dataclass
class World:
    """The **open-ended** half: a flat, persistent map of locations that always
    exist. No story graph, no chapters, no victory condition — the graph belongs
    to adventures. Its size is bounded by the world channel pool: each location
    is a channel that every player keeps configured."""
    locations: list[str] = field(default_factory=list)
    spawn: str = ""        # where new characters are born; empty = the first location


@dataclass
class Adventure:
    """The **close-ended** half: an instanced story with its own chapter graph,
    rooms and monsters. Self-contained on purpose — one file you can drop into
    an existing world, the way a D&D module plugs into a campaign."""
    id: str
    title: str
    description: str = ""
    key_phrase: str = ""              # -> this adventure's own readable PSK, so recycling
    #                                   the channel slots doesn't let past players listen in
    entry: list[str] = field(default_factory=list)   # conditions that open the hook (AND)
    on_all_down: str = ""             # instance flag raised when every member present is down
    start_chapter: str = ""
    chapters: dict[str, Chapter] = field(default_factory=dict)
    locations: dict[str, Location] = field(default_factory=dict)
    monsters: dict[str, Monster] = field(default_factory=dict)   # inline definitions/overrides


@dataclass
class Campaign:
    """A whole campaign: the persistent world and its locations, the starting
    values, the shop, and the adventures that can be run on top of it.

    `id` is the machine key a save file names to declare which campaign it
    belongs to. It is deliberately separate from `name` (human text, freely
    editable) and from the file name (renaming the file must not orphan
    saves)."""
    id: str
    name: str
    description: str
    key_phrase: str                   # -> the readable PSK of the public channels
    world: World
    locations: dict[str, Location]    # the world's rooms
    character_start: CharacterStart
    shop: Shop | None
    adventures: dict[str, Adventure] = field(default_factory=dict)
    turn_limit: int = 120     # seconds a combat turn lasts before it expires


# --- Character origins -------------------------------------------------

@dataclass
class OriginOption:
    """A choice at an origin step. Applies `effects` (stat deltas) to the
    character being built, appends `lore` to the backstory, and moves to
    the `next` step — or ends creation when `next` is None."""
    text: str
    lore: str = ""
    effects: dict[str, str] = field(default_factory=dict)  # stat -> "+2" / "+1d4"
    next: str | None = None


@dataclass
class OriginStep:
    """One prompt of an origin plus the options the player may pick."""
    id: str
    prompt: str
    options: list[OriginOption] = field(default_factory=list)


@dataclass
class Origin:
    """A character origin: a small decision graph the player walks at
    creation, entered at `start`, each choice shaping stats and backstory."""
    id: str
    name: str
    intro: str
    start: str
    steps: dict[str, OriginStep]
