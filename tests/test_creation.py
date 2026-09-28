"""Guided character creation: the origin walk, seeded rolls, rebirth rules."""

from engine.dispatch import handle_message
from helpers import new_world
from engine.message import Message


def _fresh_world(world_seed=0):
    return new_world(with_origins=True, world_seed=world_seed)


def _dm(world, node, text):
    return handle_message(world, Message(node, "dm", None, "DM", text))


def _create_mercenario(world, node="J1", name="Grognak", desc="-"):
    """Walk the full guided flow: name -> mercenario -> two choices -> description."""
    _dm(world, node, f"crear {name}")   # -> list origins
    _dm(world, node, "2")               # origins sorted: 1) clero  2) mercenario
    _dm(world, node, "1")               # primera_sangre: fight to the end
    _dm(world, node, "1")               # el_trato: take the gold -> ask description
    return _dm(world, node, desc)       # description -> ends creation


# --- the happy path ----------------------------------------------------

def test_full_creation_births_a_character():
    w = _fresh_world()
    replies = _create_mercenario(w)
    assert "J1" not in w.pending          # creation finished
    c = w.characters["J1"]
    assert c.name == "Grognak"
    assert c.origin == "mercenario"
    assert c.location == "plaza"          # first location of the start chapter
    assert c.hp == c.max_hp               # born at full hp
    assert len(c.backstory) == 2          # one lore line per choice
    assert any("PV" in r.text for r in replies)   # final stats were reported


def test_creation_applies_effects_from_the_seed():
    w = _fresh_world()
    _create_mercenario(w)
    c = w.characters["J1"]
    # base 3 +2 (fight) = 5 attack; base 15 +10 (gold) = 25 gold; hit 70 -5 = 65
    assert c.attack == 5 and c.gold == 25 and c.hit_chance == 65
    assert 21 <= c.max_hp <= 24           # base 20 + 1d4


def test_creation_is_reproducible_for_a_world_seed():
    a, b = _fresh_world(world_seed=7), _fresh_world(world_seed=7)
    _create_mercenario(a)
    _create_mercenario(b)
    ca, cb = a.characters["J1"], b.characters["J1"]
    assert (ca.max_hp, ca.attack, ca.gold, ca.hit_chance) == \
           (cb.max_hp, cb.attack, cb.gold, cb.hit_chance)


# --- description & branching -------------------------------------------

def test_player_description_is_captured():
    w = _fresh_world()
    _dm(w, "J1", "crear Grim")
    _dm(w, "J1", "2")                    # origin
    _dm(w, "J1", "1")                    # step 1
    _dm(w, "J1", "1")                    # step 2 -> asks for the description last
    _dm(w, "J1", "Un bruto con un corazón secreto")
    assert w.characters["J1"].description == "Un bruto con un corazón secreto"


# --- guards ------------------------------------------------------------

def test_dm_during_creation_is_not_a_command():
    w = _fresh_world()
    _dm(w, "J1", "crear Grognak")        # now at choose_origin
    replies = _dm(w, "J1", "estado")     # not a digit -> treated as an answer, not `status`
    assert "J1" in w.pending             # still creating
    assert replies and "número" in replies[0].text.lower()


def test_invalid_origin_choice_reprompts():
    w = _fresh_world()
    _dm(w, "J1", "crear Grognak")
    replies = _dm(w, "J1", "9")          # out of range
    assert "J1" in w.pending
    assert replies and "número" in replies[0].text.lower()


def test_cannot_create_twice():
    w = _fresh_world()
    _create_mercenario(w)
    replies = _dm(w, "J1", "crear Otro")
    assert "ya tienes" in replies[0].text.lower()
    assert w.characters["J1"].name == "Grognak"   # unchanged


def test_birth_is_announced_publicly():
    w = _fresh_world()
    replies = _create_mercenario(w)               # replies of the finalizing step
    assert any(r.kind == "channel" and r.target == "plaza" for r in replies)


def test_weird_digit_input_does_not_crash():
    w = _fresh_world()
    _dm(w, "J1", "crear Grognak")                  # at choose_origin
    replies = _dm(w, "J1", "²")                    # isdigit() True but int() would raise
    assert "J1" in w.pending
    assert replies and "número" in replies[0].text.lower()


# --- rules decided 2026-09-27 ------------------------------------------

def test_an_origin_can_bring_a_character_into_a_faction():
    """Whether a faction is a birthright is the campaign's call, not the
    engine's (Marco, 2026-09-27)."""
    w = _fresh_world()
    first = w.origins["mercenario"].graph.steps["primera_sangre"].options[0]
    first.join_faction = "milicia"
    _create_mercenario(w)
    assert w.characters["J1"].faction == "milicia"


def test_origins_are_listed_in_the_campaigns_declared_order():
    w = _fresh_world()
    w.origins["mercenario"].order = -1          # declared first
    listing = next(r.text for r in _dm(w, "J1", "crear Ana") if "1)" in r.text)
    assert listing.index(w.origins["mercenario"].name) < listing.index(w.origins["clero"].name)


def test_an_origin_cannot_leave_a_faction(tmp_path):
    """A character being born belongs to no faction yet."""
    from pathlib import Path

    import pytest

    from engine.errors import ContentError
    from engine.loader import load_origin
    from helpers import CAMPAIGN
    text = (Path(CAMPAIGN).parent / "origins" / "mercenario.toml").read_text(encoding="utf-8")
    anchor = "[[steps.primera_sangre.options]]\n"
    assert anchor in text
    bad = tmp_path / "mercenario.toml"
    bad.write_text(text.replace(anchor, anchor + "leave_faction = true\n", 1), encoding="utf-8")
    with pytest.raises(ContentError, match="leave a faction"):
        load_origin(bad)
