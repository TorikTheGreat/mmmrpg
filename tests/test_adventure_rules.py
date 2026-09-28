"""The invariants the world/adventure split rests on.

Each of these was found unprotected by a review pass — they are the rules that
make the design work, so they get tests of their own rather than living only in
the prose of DESIGN.md.
"""

import pytest

from engine import story
from engine.errors import ContentError
from engine.loader import load_adventure
from engine.render import look_text
from pathlib import Path

from helpers import ADVENTURE, CONTENT, HOOK_FLAG, enter_adventure, new_world, with_char


# --- the hook is the gate ----------------------------------------------

def test_admit_refuses_a_player_who_has_not_earned_the_hook():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert w.admit("J1", ADVENTURE) is None          # no flag, no entry
    assert w.characters["J1"].adventure == ""
    assert not w.running                             # and nothing was even started


def test_admit_accepts_once_the_hook_is_earned():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add(HOOK_FLAG)
    assert w.admit("J1", ADVENTURE) is not None
    assert char.adventure == ADVENTURE


def test_force_is_the_only_way_past_the_hook():
    """A GM/admin override exists, but it has to be asked for explicitly."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert w.admit("J1", ADVENTURE, force=True) is not None


# --- a replaced character leaves the roster behind ----------------------

def test_re_rolling_a_character_clears_it_from_the_roster():
    w = new_world()
    with_char(w, "J1", location="plaza")
    inst = enter_adventure(w, "J1")
    w.forget("J1")
    assert "J1" not in inst.roster


def test_a_wipe_still_registers_after_a_survivor_re_rolls():
    """Without clearing the roster a reborn player counts as a living member,
    so the party wipe never fires and the dead are stranded in a crypt that
    never closes."""
    w = new_world()
    for node in ("J1", "J2"):
        with_char(w, node, location="plaza")
        enter_adventure(w, node)
    inst = w.running[ADVENTURE]
    w.characters["J1"].hp = 0
    w.characters["J2"].hp = 0
    w.forget("J2")                                   # J2 re-rolled into a fresh character
    story.advance_story(w)
    assert "grupo_caido" in inst.flags


# --- an ending is what the content declared -----------------------------

def test_a_terminal_chapter_ends_the_adventure_even_with_a_room():
    w = new_world()
    with_char(w, "J1", location="plaza")
    inst = enter_adventure(w, "J1")
    inst.adventure.chapters["victoria"].locations = ["cripta"]   # an epilogue room
    inst.flags.add("goblin_muerto")
    story.advance_story(w)
    assert not w.running                             # still torn down: `terminal` decided it
    assert w.characters["J1"].adventure == ""


# --- rendering must not care which half of the content a room came from --

def test_an_adventures_own_rooms_still_render_their_name():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")                         # relocated into the crypt
    assert "La cripta del goblin" in look_text(w, "n1", char)


# --- one adventure at a time (the slot budget is real) ------------------

def test_a_second_adventure_is_refused_rather_than_sharing_channels():
    import dataclasses

    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    assert list(w.running) == [ADVENTURE]             # the first one took the slots

    # a genuinely distinct second bundle, so the refusal cannot pass for the wrong reason
    other = dataclasses.replace(w.adventures[ADVENTURE], id="otra")
    w.adventures["otra"] = other
    assert w.start_adventure("otra") is None          # no free slot: refuse, never share
    assert list(w.running) == [ADVENTURE]             # ...and the first is untouched


# --- the loader catches content that would fail silently ----------------

def test_placing_one_creature_twice_in_a_chapter_is_rejected(tmp_path):
    src = (CONTENT / "adventures" / "cripta_del_goblin.toml").read_text()
    doubled = src.replace(
        '  [[chapters.descenso.encounters]]\n  monster = "goblin"\n  location = "cripta"',
        '  [[chapters.descenso.encounters]]\n  monster = "goblin"\n  location = "cripta"\n\n'
        '  [[chapters.descenso.encounters]]\n  monster = "goblin"\n  location = "cripta"', 1)
    path = tmp_path / "doubled.toml"
    path.write_text(doubled)
    with pytest.raises(ContentError, match="twice"):
        load_adventure(path, {"goblin": None})


# --- a replaced character must vanish from the fight too ----------------

def test_re_rolling_removes_the_ghost_from_the_turn_order():
    """Left in `combat.order`, a reborn character reads as a live combatant: the
    fight announces turns for someone standing in another room and never reaches
    defeat, because `_live_players` keeps seeing the ghost."""
    from engine.dispatch import handle_message
    from engine.message import Message

    w = new_world()
    for node in ("J1", "J2"):
        with_char(w, node, location="plaza", hit_chance=0, attack=1)
        enter_adventure(w, node)
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    order = w.combats["cripta"].order
    assert "J1" in order and "J2" in order

    w.forget("J1")                                   # J1 died and re-rolled
    assert "J1" not in w.combats["cripta"].order
    assert w.combats["cripta"].current < len(w.combats["cripta"].order)   # pointer still sane


def test_forget_keeps_the_turn_pointer_on_the_same_combatant():
    w = new_world()
    for node in ("J1", "J2", "J3"):
        with_char(w, node, location="plaza", hit_chance=0, attack=1)
        enter_adventure(w, node)
    from engine.state import CombatState
    w.combats["cripta"] = CombatState(location="cripta", order=["J1", "J2", "J3"],
                                      current=2, adventure=ADVENTURE)
    w.forget("J1")                                   # someone *before* the current actor leaves
    combat = w.combats["cripta"]
    assert combat.order == ["J2", "J3"]
    assert combat.order[combat.current] == "J3"      # still the same player's turn


# --- content that could never work is rejected at load ------------------

def test_an_adventure_without_a_hook_is_rejected():
    src = (CONTENT / "adventures" / "cripta_del_goblin.toml").read_text()
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "a.toml"
        path.write_text(src.replace('entry = ["flag.vio_el_robo"]', "entry = []"))
        with pytest.raises(ContentError, match="entry"):
            load_adventure(path, {"goblin": None})


def test_an_adventure_starting_on_a_terminal_chapter_is_rejected():
    src = (CONTENT / "adventures" / "cripta_del_goblin.toml").read_text()
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "a.toml"
        path.write_text(src.replace('start_chapter = "descenso"', 'start_chapter = "victoria"'))
        with pytest.raises(ContentError, match="terminal"):
            load_adventure(path, {"goblin": None})


def test_a_return_to_that_is_not_a_world_room_is_rejected():
    from engine.loader import Content, validate_content
    from helpers import load_all

    campaign, adventures, _, npcs, quests, factions = load_all()
    adventures[ADVENTURE].chapters["victoria"].return_to = "ninguna_parte"
    with pytest.raises(ContentError, match="return_to"):
        validate_content(Content(campaign, adventures=adventures,
                                 npcs=npcs, quests=quests, factions=factions))


# --- doors, leaving, and where rooms live -------------------------------------

def test_an_adventure_without_a_hook_admits_nobody():
    w = new_world()
    with_char(w, "J1", location="plaza")
    w.adventures["cripta_del_goblin"].entry = []
    assert not w.may_enter("J1", "cripta_del_goblin")


def test_no_free_slot_no_admission():
    w = new_world()
    with_char(w, "J1", location="plaza")
    with_char(w, "J2", location="plaza")
    enter_adventure(w, "J1")
    w.characters["J2"].flags.add("acepte_el_encargo")
    assert w.admit("J2", "la_bodega_del_cuervo") is None
    assert w.characters["J2"].adventure == ""


def test_leaving_keeps_the_adventure_for_those_who_stay():
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, location="plaza")
        enter_adventure(w, n)
    home = w.leave_adventure("J1")
    assert home == "plaza" and w.characters["J1"].location == "plaza"
    assert "cripta_del_goblin" in w.running


def test_a_room_resolves_wherever_it_lives():
    w = new_world()
    assert w.location("plaza").id == "plaza"
    assert w.location("cripta") is None                  # not running: not a place
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    assert w.location("cripta").id == "cripta"
    assert w.location("no_existe") is None
