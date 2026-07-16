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
class Chapter:
    """A story node. Declares the locations active during this chapter and
    the edges out of it. `terminal` marks an ending (no outgoing edges)."""
    id: str
    title: str
    description: str = ""
    locations: list[str] = field(default_factory=list)
    paths: list[Edge] = field(default_factory=list)
    terminal: bool = False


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
    """A monster: its combat definition plus where it is placed in this
    campaign (`locations`)."""
    id: str
    name: str
    hp: int
    damage: int
    hit_chance: int
    loot_gold: int = 0
    description: str = ""
    locations: list[str] = field(default_factory=list)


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
class Campaign:
    """A whole campaign: its story graph, the world's locations, the
    starting values, the shop, and the monster bestiary/placement."""
    name: str
    description: str
    start_node: str
    chapters: dict[str, Chapter]
    locations: dict[str, Location]
    character_start: CharacterStart
    shop: Shop | None
    monsters: dict[str, Monster]
    turn_limit: int = 30      # seconds a combat turn lasts before it expires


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
