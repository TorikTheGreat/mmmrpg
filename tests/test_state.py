"""Core state rules: seeded effects, character lifecycle, adventure instancing."""

import random

import pytest

from helpers import new_world
from mmmrpg.engine.model import CharacterStart
from mmmrpg.engine.state import (
    WorldState, apply_effects, character_rng, full_heal,
    new_character, roll_effect,
)
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = CharacterStart(max_hp=20, gold=15, attack=3, hit_chance=70,
                       default_description="nobody")


# --- character creation from starting values ---------------------------

def test_new_character_starts_at_full_hp():
    c = new_character("Grognak", START, seed=1)
    assert c.hp == c.max_hp == 20
    assert (c.gold, c.attack, c.hit_chance) == (15, 3, 70)
    assert c.creation_seed == 1
    assert c.description == "nobody"   # fallback default
    assert c.alive


def test_full_heal_restores_hp():
    c = new_character("Grognak", START, seed=1)
    c.hp = 5
    full_heal(c)
    assert c.hp == 20


# --- effect rolling ----------------------------------------------------

def test_roll_effect_integer():
    rng = random.Random(0)
    assert roll_effect("+2", rng) == 2
    assert roll_effect("-1", rng) == -1
    assert roll_effect("5", rng) == 5


def test_roll_effect_dice_in_range():
    rng = random.Random(0)
    for _ in range(50):
        assert 1 <= roll_effect("+1d4", rng) <= 4
        assert 2 <= roll_effect("2d6", rng) <= 12


def test_roll_effect_is_reproducible_for_a_seed():
    a = [roll_effect("+1d6", random.Random(42)) for _ in range(1)]
    b = [roll_effect("+1d6", random.Random(42)) for _ in range(1)]
    assert a == b
    # a shared rng advances deterministically
    r1, r2 = random.Random(7), random.Random(7)
    assert [roll_effect("+1d20", r1) for _ in range(5)] == \
           [roll_effect("+1d20", r2) for _ in range(5)]


def test_roll_effect_malformed_raises():
    with pytest.raises(ValueError):
        roll_effect("abc", random.Random(0))


# --- applying effects to a character -----------------------------------

def test_apply_integer_effects():
    c = new_character("G", START, seed=1)
    apply_effects(c, {"attack": "+2", "gold": "-5"}, character_rng(c))
    assert c.attack == 5 and c.gold == 10


def test_apply_effects_is_reproducible():
    c1 = new_character("A", START, seed=99)
    c2 = new_character("B", START, seed=99)
    effects = {"max_hp": "+1d4", "attack": "+1d6"}
    apply_effects(c1, effects, character_rng(c1))
    apply_effects(c2, effects, character_rng(c2))
    assert (c1.max_hp, c1.attack) == (c2.max_hp, c2.attack)


def test_apply_effects_unknown_stat_raises():
    c = new_character("G", START, seed=1)
    with pytest.raises(ValueError, match="unknown stat"):
        apply_effects(c, {"charisma": "+1"}, character_rng(c))


# --- world state -------------------------------------------------------

def test_worldstate_starts_in_the_world_with_no_adventure_running():
    w = new_world()
    assert w.world_locations == ["plaza", "tienda", "taberna"]
    assert w.spawn_room == "plaza"     # declared, or the first room
    assert not w.running               # the world is live; adventures start on demand


def test_worldstate_occupants():
    campaign = new_world().campaign
    w = WorldState.new(campaign)
    a = new_character("A", campaign.character_start, seed=1)
    b = new_character("B", campaign.character_start, seed=2)
    a.location = b.location = "plaza"
    w.characters["nodeA"] = a
    w.characters["nodeB"] = b
    plaza = w.occupants("plaza")
    assert len(plaza) == 2 and a in plaza and b in plaza
    assert w.occupants("cripta") == []
