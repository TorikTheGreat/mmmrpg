"""CONTENT structures (campaign / origin config).

This is the "schema" (category 1 in DESIGN §12): the fixed shape the engine
understands. Concrete values live in the TOML files; runtime state
(Character, occupancy, turns, PendingInteraction) is defined elsewhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# --- Campaign ----------------------------------------------------------

@dataclass
class Location:
    id: str
    name: str
    description: str = ""


@dataclass
class Edge:
    """Story-graph edge (DESIGN §6): which chapter it jumps to and under
    what conditions (a list means AND)."""
    to: str
    conditions: list[str] = field(default_factory=list)


@dataclass
class Chapter:
    id: str
    title: str
    description: str = ""
    locations: list[str] = field(default_factory=list)
    paths: list[Edge] = field(default_factory=list)
    terminal: bool = False


@dataclass
class ShopItem:
    id: str
    name: str
    price: int
    props: dict = field(default_factory=dict)  # damage, heal, ... (varies per item)


@dataclass
class Shop:
    location: str
    items: list[ShopItem] = field(default_factory=list)


@dataclass
class Monster:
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
    """Starting values (category 2 in DESIGN §12): base stats + fallback."""
    max_hp: int
    gold: int
    attack: int
    hit_chance: int
    default_description: str = ""


@dataclass
class Campaign:
    name: str
    description: str
    start_node: str
    chapters: dict[str, Chapter]
    locations: dict[str, Location]
    character_start: CharacterStart
    shop: Shop | None
    monsters: dict[str, Monster]


# --- Character origins (DESIGN §13) -----------------------------------

@dataclass
class OriginOption:
    text: str
    lore: str = ""
    effects: dict[str, str] = field(default_factory=dict)  # stat -> "+2" / "+1d4"
    next: str | None = None  # None => this option ends creation


@dataclass
class OriginStep:
    id: str
    prompt: str
    options: list[OriginOption] = field(default_factory=list)


@dataclass
class Origin:
    id: str
    name: str
    intro: str
    start: str
    steps: dict[str, OriginStep]
