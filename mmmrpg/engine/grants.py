"""What a grant DOES to the world — the state half of the option vocabulary.

A dialogue option, an adventure's `[abandon]`, a quest's `[complete]` and
an item's `use` all speak the same vocabulary (flags, world and adventure
flags, items given and taken, stat effects). This module is the one place that vocabulary changes state, so a
new consequence (or a rule like debts) is written once. Each caller narrates
its own way — a quest completing and a choice being made read differently to
the player — and handles its own follow-ups (keys, quests, foundings).

Creation is the exception on purpose: an origin's choices are *recorded* and
replayed from the character's seed at birth (engine/creation.py), so a whole
character is reproducible from its seed and its answers.
"""

from __future__ import annotations

from typing import NamedTuple

from .model import InteractionOption
from .state import (
    Character, WorldState, apply_rolled, roll_effects, settle_debt, take_off_lost,
)


class Granted(NamedTuple):
    """What a grant left for its caller to tell: the gold still owed (0 when
    solvent) and the items it took off the character's back."""
    owed: int
    taken_off: list[str]


def apply(world: WorldState, char: Character, grant: InteractionOption, *,
          rolled: dict[str, int] | None = None, lethal: bool = False) -> Granted:
    """Apply a grant's flags, items and stat effects to `char` and the world.

    `rolled` carries effects already rolled by the caller (a dialogue rolls
    first, to check the purse); otherwise they are rolled here from the
    seeded dialogue stream. `take_items` is taken as far as it is carried —
    the callers that may take (a dialogue, `usar`) refuse beforehand what
    isn't all there. Gold never goes below 0 (state.settle_debt): what is
    missing is returned as owed.

    Worn items come off only if, once the WHOLE grant applied (takes and
    gives), the character no longer carries them: a smith who takes the
    sword and hands it back sharpened leaves it worn.

    `hp` moves current hit points. Whatever the grant does, 0 <= hp <=
    max_hp afterwards; and unless `lethal` (an item used in a fight),
    neither hp nor max_hp goes below 1: a conversation does not kill
    (Claude's default, revisable).

    A dead character receives nothing: a corpse is never healed, paid or
    flagged — dying is final, whatever was granted in the same breath."""
    if not char.alive:
        return Granted(0, [])
    char.flags.update(grant.set_flags)
    char.flags.difference_update(grant.clear_flags)
    world.flags.update(grant.set_world_flags)
    if grant.set_adventure_flags:
        inst = world.instance_for(char)
        if inst is not None:                     # outside an adventure there is none
            inst.flags.update(grant.set_adventure_flags)
    for item in grant.take_items:
        if item in char.inventory:
            char.inventory.remove(item)
    char.inventory.extend(grant.give_items)
    taken_off = take_off_lost(char)
    if rolled is None and grant.effects:
        rolled = roll_effects(grant.effects, world.dialogue_rng())
    if not rolled:
        return Granted(0, taken_off)
    alive = char.hp > 0
    apply_rolled(char, rolled)
    # Bounded AFTER every delta: a max_hp drop must not leave hp above it, and
    # an `hp` gain is measured against the max this same grant may raise.
    floor = 1 if alive and not lethal else 0
    char.max_hp = max(char.max_hp, floor)
    char.hp = max(floor, min(char.hp, char.max_hp))
    return Granted(settle_debt(char), taken_off)
