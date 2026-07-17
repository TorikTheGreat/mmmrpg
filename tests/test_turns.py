from pathlib import Path

from engine import combat
from engine.dispatch import handle_message
from engine.loader import load_campaign
from engine.state import WorldState, new_character
from transport.base import Message

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN = ROOT / "content" / "poc_adventure.toml"


def _make_world(players, *, world_seed=0, turn_limit=30, hit_chance=0, attack=1):
    campaign = load_campaign(CAMPAIGN)
    w = WorldState.new(campaign, world_seed=world_seed)
    w.campaign.turn_limit = turn_limit
    for node, name in players:
        c = new_character(name, campaign.character_start, seed=1)
        c.location, c.hit_chance, c.attack = "cripta", hit_chance, attack
        w.characters[node] = c
    return w


def _atk(w, node, now=0.0, target="goblin"):
    return handle_message(w, Message(node, "channel", "cripta", None, f"!atacar {target}"), now)


# --- combat starts, turns cycle ----------------------------------------

def test_attack_starts_combat_and_announces_a_turn():
    w = _make_world([("J1", "Ann")], hit_chance=0)     # miss, so combat continues
    replies = _atk(w, "J1", now=0)
    assert "cripta" in w.combats
    assert any("Turno de" in r.text for r in replies)  # a turn is announced after the goblin acts


def test_out_of_turn_is_rejected():
    w = _make_world([("J1", "Ann"), ("J2", "Bob")], hit_chance=0)
    _atk(w, "J1", now=0)                                # after J1 it's J2's turn
    replies = _atk(w, "J1", now=0)                      # J1 tries again, out of turn
    assert any(r.kind == "dm" and "no es tu turno" in r.text.lower() for r in replies)


def test_monster_dies_ends_combat_in_victory():
    w = _make_world([("J1", "Ann")], hit_chance=100, attack=100)   # one-shot
    replies = _atk(w, "J1", now=0)
    assert "cripta" not in w.combats                   # combat ended
    assert any("Victoria" in r.text for r in replies)


# --- the clock: staggered reminders and expiry -------------------------

def test_reminders_at_thirds_then_expiry():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    _atk(w, "J1", now=0)                                # J1's turn, deadline = 30
    c = w.combats["cripta"]
    assert c.deadline == 30 and c.reminders == 0

    assert combat.tick(w, 5) == []                      # 1/3 not yet elapsed (remaining 25)
    r1 = combat.tick(w, 10)                             # 1/3 elapsed (remaining 20)
    assert any("quedan" in x.text for x in r1) and c.reminders == 1

    assert combat.tick(w, 15) == []                     # not yet 2/3
    r2 = combat.tick(w, 21)                             # 2/3 elapsed (remaining 9)
    assert any("quedan" in x.text for x in r2) and c.reminders == 2

    r3 = combat.tick(w, 31)                             # expired
    assert any("pierde el turno" in x.text for x in r3)


def test_player_death_ends_combat_in_defeat():
    w = _make_world([("J1", "Ann")], hit_chance=0)     # J1 always misses
    w.characters["J1"].hp = 1
    w.monsters["goblin"].hit_chance = 100              # goblin always hits
    replies = _atk(w, "J1", now=0)                      # J1 misses; goblin's turn drops Ann
    assert w.characters["J1"].hp == 0
    assert "cripta" not in w.combats                   # combat ended
    assert any("Derrota" in r.text for r in replies)


def test_acting_cancels_pending_reminders():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    _atk(w, "J1", now=0)
    combat.tick(w, 10)                                  # reminder 1 fired
    assert w.combats["cripta"].reminders == 1
    _atk(w, "J1", now=12)                               # J1 acts -> new turn, reminders reset
    assert w.combats["cripta"].reminders == 0


# --- review regressions ------------------------------------------------

def test_dead_character_channel_action_is_ignored():
    w = _make_world([("J1", "Ann")], hit_chance=100, attack=5)
    w.characters["J1"].hp = 0
    replies = _atk(w, "J1", now=0)                       # !atacar on a channel
    assert replies == []                                # ignored, no combat
    assert "cripta" not in w.combats and w.monsters["goblin"].hp == 10


def test_dead_character_dm_action_gets_dead_message():
    w = _make_world([("J1", "Ann")], hit_chance=100)
    w.characters["J1"].hp = 0
    replies = handle_message(w, Message("J1", "dm", None, "DM", "estado"))
    assert any("muerto" in r.text.lower() for r in replies)


def test_dead_character_can_create_a_new_one():
    w = _make_world([("J1", "Ann")], hit_chance=100)
    w.characters["J1"].hp = 0
    replies = handle_message(w, Message("J1", "dm", None, "DM", "crear Bob"))
    assert "J1" in w.pending                             # creation started
    assert not any("ya tienes" in r.text.lower() for r in replies)


def test_cannot_move_during_combat():
    w = _make_world([("J1", "Ann")], hit_chance=0)
    _atk(w, "J1", now=0)                                # combat active in cripta
    replies = handle_message(w, Message("J1", "dm", None, "DM", "ir tienda"))
    assert any("combate" in r.text.lower() for r in replies)
    assert w.characters["J1"].location == "cripta"      # didn't move


def test_late_joiner_is_added_to_the_order():
    w = _make_world([("J1", "Ann")], hit_chance=0)      # only J1 present at start
    _atk(w, "J1", now=0)                                # combat starts [J1, goblin]
    bob = new_character("Bob", w.campaign.character_start, seed=2)
    bob.location, bob.hit_chance, bob.attack = "cripta", 0, 1
    w.characters["J2"] = bob
    replies = _atk(w, "J2", now=0)                      # Bob wanders in and attacks
    assert "J2" in w.combats["cripta"].order            # joined the fight
    assert any("no es tu turno" in r.text.lower() for r in replies)


def test_coarse_tick_fires_one_reminder_and_does_not_stick():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    _atk(w, "J1", now=0)                                # deadline 30
    r = combat.tick(w, 25)                              # remaining 5, past both thresholds
    assert any("quedan" in x.text for x in r)
    assert w.combats["cripta"].reminders == 2
