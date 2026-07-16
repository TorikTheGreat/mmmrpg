"""Runtime game state and the rules that mutate it.

Unlike `model.py` (immutable content loaded from TOML), these structures
change during play. Randomness is *seeded* and reproducible: every roll
comes from a character's `creation_seed` (or, later, a world seed), so a
given state plus seed always produces the same result — never a bare
`random()`.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from .model import STATS, Campaign, CharacterStart, Origin

# An effect is "<sign><value>", value being an integer or NdM dice.
# Groups: sign, dice count (may be empty => 1), dice faces, flat integer.
_EFFECT_RE = re.compile(r"^([+-]?)(?:(\d*)d(\d+)|(\d+))$")


# --- Character ---------------------------------------------------------

@dataclass
class Character:
    """A player's character: runtime state, mutated during play.

    `max_hp`/`gold`/`attack`/`hit_chance` are the live stats. `backstory`
    accumulates the events chosen during creation; `description` is the
    player's own words. `creation_seed` makes creation rolls reproducible.
    """
    name: str
    origin: str = ""
    description: str = ""
    backstory: list[str] = field(default_factory=list)
    max_hp: int = 0
    hp: int = 0
    gold: int = 0
    attack: int = 0
    hit_chance: int = 0
    location: str = ""
    inventory: list[str] = field(default_factory=list)
    creation_seed: int = 0

    @property
    def alive(self) -> bool:
        return self.hp > 0


def new_character(name: str, start: CharacterStart, *, seed: int) -> Character:
    """Build a character from the campaign's starting values, at full hp.

    The description defaults to the campaign fallback; the creation flow may
    replace it with the player's own text.
    """
    return Character(
        name=name,
        description=start.default_description,
        max_hp=start.max_hp, hp=start.max_hp,
        gold=start.gold, attack=start.attack, hit_chance=start.hit_chance,
        creation_seed=seed,
    )


def full_heal(character: Character) -> None:
    """Set current hp back to max_hp."""
    character.hp = character.max_hp


def character_rng(character: Character) -> random.Random:
    """A deterministic RNG seeded from the character's creation seed."""
    return random.Random(character.creation_seed)


# --- Effects -----------------------------------------------------------

def roll_effect(expr: str, rng: random.Random) -> int:
    """Evaluate an effect expression to a signed integer delta.

    "+2" -> 2, "-1" -> -1, "+1d4" -> 1..4, "2d6" -> 2..12. Dice are rolled
    with `rng`, so a given seed always yields the same result. Raises
    ValueError on a malformed expression.
    """
    m = _EFFECT_RE.match(expr.strip())
    if not m:
        raise ValueError(f"malformed effect expression: {expr!r}")
    sign, dice_count, dice_faces, flat = m.groups()
    if flat is not None:
        value = int(flat)
    else:
        count = int(dice_count) if dice_count else 1
        faces = int(dice_faces)
        value = sum(rng.randint(1, faces) for _ in range(count))
    return -value if sign == "-" else value


def apply_effects(character: Character, effects: dict[str, str], rng: random.Random) -> None:
    """Apply stat effects to `character`, rolling any dice with `rng`.

    Effects are applied in sorted stat order so that reordering the keys in
    a content file never changes the outcome for a given seed. Raises
    ValueError on an unknown stat.
    """
    for stat in sorted(effects):
        if stat not in STATS:
            raise ValueError(f"unknown stat: {stat}")
        setattr(character, stat, getattr(character, stat) + roll_effect(effects[stat], rng))


# --- Pending interactions ---------------------------------------------

@dataclass
class PendingCreation:
    """A character being built through the guided origin flow.

    Only serializable data is kept — no live RNG. The rolls are replayed
    from `seed` over the chosen options' `effects` when creation finalizes,
    so the whole character is reproducible from the seed and the choices.
    """
    name: str
    seed: int
    stage: str = "choose_origin"   # choose_origin -> step -> describe -> (finalize)
    description: str = ""
    origin: str | None = None
    step: str | None = None
    effects: list[dict] = field(default_factory=list)   # chosen options' effects, in order
    backstory: list[str] = field(default_factory=list)  # chosen options' lore, in order


@dataclass
class MonsterInstance:
    """A monster in play: its live hp and location, plus the combat stats
    copied from its definition."""
    id: str
    name: str
    hp: int
    location: str
    damage: int
    hit_chance: int
    loot_gold: int

    @property
    def alive(self) -> bool:
        return self.hp > 0


@dataclass
class CombatState:
    """A turn-based combat in a location. `order` lists combatant ids (player
    node ids and monster ids); `current` indexes whose turn it is. `deadline`
    is when the current player's turn expires; `reminders` counts the staggered
    re-announcements already sent (0..2). Only serializable data."""
    location: str
    order: list[str]
    current: int = 0
    deadline: float = 0.0
    reminders: int = 0


# --- World state -------------------------------------------------------

@dataclass
class WorldState:
    """The mutable state of a running game: the content it runs on (campaign
    + origins), the characters in play (keyed by their node id), the current
    chapter, and any in-progress guided interactions.

    `world_seed` + `seed_counter` deterministically mint a fresh per-character
    creation seed, so a whole session is reproducible from the world seed.
    """
    campaign: Campaign
    current_chapter: str
    characters: dict[str, Character] = field(default_factory=dict)
    origins: dict[str, Origin] = field(default_factory=dict)
    pending: dict[str, PendingCreation] = field(default_factory=dict)
    shop_stock: dict[str, int] = field(default_factory=dict)      # live count of finite-stock items
    monsters: dict[str, MonsterInstance] = field(default_factory=dict)   # monsters in play
    combats: dict[str, CombatState] = field(default_factory=dict)        # active combats by location
    world_seed: int = 0
    seed_counter: int = 0
    combat_counter: int = 0

    @classmethod
    def new(cls, campaign: Campaign, origins: dict[str, Origin] | None = None,
            *, world_seed: int = 0) -> "WorldState":
        """Start a fresh game at the campaign's start node."""
        stock: dict[str, int] = {}
        if campaign.shop:
            stock = {it.id: it.stock for it in campaign.shop.items if it.stock is not None}
        monsters = {
            m.id: MonsterInstance(
                id=m.id, name=m.name, hp=m.hp,
                location=(m.locations[0] if m.locations else ""),
                damage=m.damage, hit_chance=m.hit_chance, loot_gold=m.loot_gold)
            for m in campaign.monsters.values()
        }
        return cls(campaign=campaign, current_chapter=campaign.start_node,
                   origins=origins or {}, shop_stock=stock, monsters=monsters,
                   world_seed=world_seed)

    def combat_roll(self, sides: int) -> int:
        """A deterministic combat die roll (1..sides), advancing the combat stream."""
        r = random.Random(f"{self.world_seed}:combat:{self.combat_counter}").randint(1, sides)
        self.combat_counter += 1
        return r

    def next_seed(self) -> int:
        """Mint a fresh, deterministic per-character creation seed."""
        seed = random.Random(f"{self.world_seed}:{self.seed_counter}").randrange(2 ** 31)
        self.seed_counter += 1
        return seed

    def occupants(self, location: str) -> list[Character]:
        """Characters currently present in a location."""
        return [c for c in self.characters.values() if c.location == location]

    def active_locations(self) -> list[str]:
        """The locations active in the current chapter."""
        return self.campaign.chapters[self.current_chapter].locations
