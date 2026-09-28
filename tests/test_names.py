"""Naming things: players type what they read (mmmrpg/engine/names.py) — names
with capitals or without accents, rooms and creatures by their name, and
words too short or too ambiguous to name anything."""

from mmmrpg.engine import names
from helpers import ch, dm, enter_adventure, new_world, texts, with_char


def test_talking_by_name_and_with_a_capital_works():
    """Playtest 2026-09-24: `hablar Mira`, `hablar Borin` and `hablar Tolo` all failed."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "pregonera" in texts(dm(w, "J1", "hablar Mira")).lower()
    dm(w, "J1", "ir tienda")
    assert "borin" in texts(dm(w, "J1", "hablar Borin")).lower()


def test_names_ignore_accents_and_rooms_resolve_by_name():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    assert "Compras" in texts(dm(w, "J1", "comprar Pocion"))
    dm(w, "J1", "ir Plaza")
    assert w.characters["J1"].location == "plaza"


def test_attacking_by_the_creatures_name():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    replies = ch(w, "J1", "cripta", "!atacar Goblin")
    assert "golpea" in texts(replies)


def test_an_ambiguous_word_names_nothing():
    assert names.find("mira", [("a", "Mira Sol"), ("b", "Mira Luna")]) is None


def test_accents_are_ignored():
    assert names.find("Borín", [("x", "Borin el herrero")]) == "x"


def test_a_short_word_is_not_enough():
    assert names.find("de", [("x", "Tolo de Borin")]) is None
