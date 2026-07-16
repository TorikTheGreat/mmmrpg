"""Estructuras de CONTENIDO (config de campaña/orígenes).

Esto es el "esquema" (categoría 1 de §12): la forma fija que el motor
entiende. Los valores concretos viven en los TOML; el estado de runtime
(Character, ocupación, turnos, PendingInteraction) se define aparte.
"""

from __future__ import annotations

from dataclasses import dataclass, field


# --- Campaña -----------------------------------------------------------

@dataclass
class Location:
    id: str
    name: str
    description: str = ""


@dataclass
class Edge:
    """Arista del grafo de historia (§6): a qué capítulo se salta y bajo
    qué condiciones (lista = AND)."""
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
    props: dict = field(default_factory=dict)  # damage, heal, ... (varía por objeto)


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
    """Valores de arranque (categoría 2 de §12): stats base + relleno."""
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


# --- Orígenes de personaje (§13) --------------------------------------

@dataclass
class OriginOption:
    text: str
    lore: str = ""
    effects: dict[str, str] = field(default_factory=dict)  # stat -> "+2" / "+1d4"
    next: str | None = None  # None => la opción termina la creación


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
