"""The GM's levers (engine/gm.py): engine operations any front-end can drive.

The properties these pin: loud refusal on bad references, engine invariants
respected (a teleport is a REAL relocation, not a raw location write), and
the aftermath settled — a GM-granted flag completes a quest exactly like an
earned one.
"""

import pytest

from engine import gm
from engine.dispatch import handle_message
from helpers import dm, enter_adventure, new_world, with_char
from engine.message import Message


# --- voice --------------------------------------------------------------

def test_announce_reaches_a_live_room_and_refuses_a_dead_one():
    w = new_world()
    replies = gm.announce(w, "plaza", "Tiembla la tierra.")
    assert replies[0].kind == "channel" and replies[0].target == "plaza"
    with pytest.raises(gm.GmError, match="not a live room"):
        gm.announce(w, "cripta", "nadie oye esto")   # adventure not running


def test_whisper_requires_a_real_player():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert gm.whisper(w, "J1", "psst")[0].kind == "dm"
    with pytest.raises(gm.GmError, match="no character"):
        gm.whisper(w, "J9", "psst")


# --- flags settle the aftermath -----------------------------------------

def test_a_gm_granted_flag_completes_a_quest_like_an_earned_one():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    dm(w, "J1", "1")                          # tutorial quest granted
    gm.set_flag(w, "J1", "tutorial_completo")  # skip ahead by fiat...
    char.inventory.append("pocion")
    replies = gm.set_flag(w, "J1", "tutorial_iniciado")   # settle the sweep
    assert char.quests["primeros_pasos"].done  # ...and the quest completed
    assert any("cumplida" in r.text for r in replies)


def test_clear_flag_reaches_world_scope_with_node_none():
    w = new_world()
    w.flags.add("granero_limpio")
    gm.clear_flag(w, None, "granero_limpio")
    assert "granero_limpio" not in w.flags


# --- bodies, purses, space ----------------------------------------------

def test_heal_restores_and_reports():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = 1
    replies = gm.heal(w, "J1")
    assert char.hp == char.max_hp
    assert replies[0].kind == "dm"


def test_the_solvency_rule_binds_the_gm_too():
    w = new_world()
    with_char(w, "J1", location="plaza", gold=5)
    with pytest.raises(gm.GmError, match="negative"):
        gm.give_gold(w, "J1", -10)
    gm.give_gold(w, "J1", -5)                  # to exactly zero is fine
    assert w.characters["J1"].gold == 0


def test_give_item_validates_against_the_campaign():
    w = new_world()
    with_char(w, "J1", location="plaza")
    gm.give_item(w, "J1", "pocion")
    assert "pocion" in w.characters["J1"].inventory
    with pytest.raises(gm.GmError, match="excalibur"):
        gm.give_item(w, "J1", "excalibur")


def test_teleport_is_a_real_relocation_not_a_location_write():
    """Stealth dropped, dialogue cancelled, destination's context shown."""
    w = new_world()
    char = with_char(w, "J1", location="plaza", stealth=200)
    dm(w, "J1", "colarse taberna")
    dm(w, "J1", "hablar tabernero")
    replies = gm.teleport(w, "J1", "tienda")
    assert char.location == "tienda"
    assert not char.sneaking                   # relocations clear stealth
    assert "J1" not in w.pending               # the dialogue did not survive
    assert any(r.kind == "dm" for r in replies)


def test_teleport_refuses_cross_context_rooms():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")                   # inside the crypt
    with pytest.raises(gm.GmError, match="context"):
        gm.teleport(w, "J1", "plaza")          # world room: not their context now


def test_teleport_out_of_a_fight_leaves_no_zombie_combat():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    assert "cripta" in w.combats
    gm.teleport(w, "J1", "tunel")
    combat = w.combats.get("cripta")
    assert combat is None or "J1" not in combat.order


def test_teleporting_the_current_combatant_hands_the_turn_on():
    """The review's worst find: vacating the turn in play without advancing
    left the pointer on a creature nobody can act for — the fight froze
    forever, and even expire_turn no-oped."""
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=0, initiative=100)
    enter_adventure(w, "J1")
    with_char(w, "J2", location="plaza", hit_chance=0, initiative=0)
    enter_adventure(w, "J2")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    fight = w.combats["cripta"]
    current = fight.order[fight.current]
    assert current in w.characters                 # a player is up
    gm.teleport(w, current, "tunel", now=1.0)
    fight = w.combats.get("cripta")
    if fight is not None:                          # (the fight may have ended)
        assert fight.order[fight.current] in w.characters   # a player is up again
        assert current not in fight.order


def test_teleport_to_the_same_room_is_refused():
    """Letting it through would rip them out of their own fight for nothing."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    with pytest.raises(gm.GmError, match="already in"):
        gm.teleport(w, "J1", "plaza")


def test_a_granted_item_settles_the_aftermath():
    """`has.*` is a documented condition: a gifted potion can complete a
    quest, so the sweep must run (it didn't)."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    dm(w, "J1", "1")                              # tutorial quest granted
    assert char.quests["primeros_pasos"].objective == 1
    gm.give_item(w, "J1", "pocion")                # the objective reads has.pocion
    assert char.quests["primeros_pasos"].objective == 2


# --- time ---------------------------------------------------------------

def test_force_raid_fires_now_and_validates_the_id():
    w = new_world()
    with_char(w, "J1", location="plaza", gold=50)
    w.campaign.raids[0].chance = 100
    replies = gm.force_raid(w, "patrulla_de_cuervos", now=0.0)
    assert any(r.kind == "channel" for r in replies)
    assert w.characters["J1"].gold < 50
    with pytest.raises(gm.GmError, match="no raid"):
        gm.force_raid(w, "banda_fantasma", now=0.0)


def test_expire_turn_skips_the_stalled_player():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"))
    replies = gm.expire_turn(w, "cripta", now=1.0)
    assert any("pierde el turno" in r.text for r in replies)
    with pytest.raises(gm.GmError, match="no fight"):
        gm.expire_turn(w, "plaza", now=1.0)


# --- errors ------------------------------------------------------------------

def test_gm_errors_need_a_message():
    from engine.gm import GmError
    with pytest.raises(TypeError):
        GmError("")


def test_gm_refuses_unknown_references_but_never_hides_engine_bugs(monkeypatch):
    from engine import raids
    w = new_world()
    with pytest.raises(gm.GmError, match="no raid"):
        gm.force_raid(w, "nadie", 0.0)
    with pytest.raises(gm.GmError, match="no fight"):
        gm.expire_turn(w, "plaza", 0.0)
    if w.campaign.raids:
        def broken(*a, **k):
            raise ValueError("Reply needs a target")
        monkeypatch.setattr(raids, "force", broken)
        with pytest.raises(ValueError, match="target"):
            gm.force_raid(w, w.campaign.raids[0].id, 0.0)
