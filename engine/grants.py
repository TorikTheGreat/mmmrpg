"""What a grant DOES to the world — the state half of the option vocabulary.

A dialogue option, an adventure's `[abandon]` and a quest's `[complete]` all
speak the same vocabulary (flags, world and adventure flags, items, stat
effects). This module is the one place that vocabulary changes state, so a
new consequence (or a rule like debts) is written once. Each caller narrates
its own way — a quest completing and a choice being made read differently to
the player — and handles its own follow-ups (keys, quests, foundings).

Creation is the exception on purpose: an origin's choices are *recorded* and
replayed from the character's seed at birth (engine/creation.py), so a whole
character is reproducible from its seed and its answers.
"""

from __future__ import annotations

from .model import InteractionOption
from .state import Character, WorldState, apply_rolled, roll_effects, settle_debt


def apply(world: WorldState, char: Character, grant: InteractionOption, *,
          rolled: dict[str, int] | None = None) -> int:
    """Apply a grant's flags, items and stat effects to `char` and the world.

    `rolled` carries effects already rolled by the caller (a dialogue rolls
    first, to check the purse); otherwise they are rolled here from the
    seeded dialogue stream. Returns the gold the character now owes (0 when
    solvent) — gold never goes below 0 (state.settle_debt)."""
    char.flags.update(grant.set_flags)
    char.flags.difference_update(grant.clear_flags)
    world.flags.update(grant.set_world_flags)
    if grant.set_adventure_flags:
        inst = world.instance_for(char)
        if inst is not None:                     # outside an adventure there is none
            inst.flags.update(grant.set_adventure_flags)
    char.inventory.extend(grant.give_items)
    if rolled is None and grant.effects:
        rolled = roll_effects(grant.effects, world.dialogue_rng())
    if not rolled:
        return 0
    apply_rolled(char, rolled)
    char.hp = min(char.hp, char.max_hp)          # a max_hp *drop* must not leave hp above it
    return settle_debt(char)
