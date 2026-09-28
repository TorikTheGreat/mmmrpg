"""Turn-based combat over the channel: whose turn it is, reminders and
expiry on the clock, victory and defeat, joining and fleeing a fight."""

from mmmrpg.engine import combat
from mmmrpg.engine.state import new_character
from helpers import attack, dm, enter_adventure, new_world, with_char


def _make_world(players, *, world_seed=0, turn_limit=30, hit_chance=0, attack=1):
    """Players inside the running adventure, where the goblin stands."""
    w = new_world(world_seed=world_seed)
    w.campaign.turn_limit = turn_limit
    for node, name in players:
        with_char(w, node, name=name, location="plaza", hit_chance=hit_chance, attack=attack)
        enter_adventure(w, node)          # admitted -> relocated into the crypt
    return w


# --- combat starts, turns cycle ----------------------------------------

def test_attack_starts_combat_and_announces_a_turn():
    w = _make_world([("J1", "Ann")], hit_chance=0)     # miss, so combat continues
    replies = attack(w, "J1", "cripta", "goblin", now=0)
    assert "cripta" in w.combats
    assert any("Turno de" in r.text for r in replies)  # a turn is announced after the goblin acts


def test_out_of_turn_is_rejected():
    w = _make_world([("J1", "Ann"), ("J2", "Bob")], hit_chance=0)
    attack(w, "J1", "cripta", "goblin", now=0)                                # after J1 it's J2's turn
    replies = attack(w, "J1", "cripta", "goblin", now=0)                      # J1 tries again, out of turn
    assert any(r.kind == "dm" and "no es tu turno" in r.text.lower() for r in replies)


def test_monster_dies_ends_combat_in_victory():
    w = _make_world([("J1", "Ann")], hit_chance=100, attack=100)   # one-shot
    replies = attack(w, "J1", "cripta", "goblin", now=0)
    assert "cripta" not in w.combats                   # combat ended
    assert any("Victoria" in r.text for r in replies)


# --- the clock: staggered reminders and expiry -------------------------

def test_reminders_at_thirds_then_expiry():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    attack(w, "J1", "cripta", "goblin", now=0)                                # J1's turn, deadline = 30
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
    w.running["cripta_del_goblin"].monsters["goblin"].hit_chance = 100              # goblin always hits
    replies = attack(w, "J1", "cripta", "goblin", now=0)                      # J1 misses; goblin's turn drops Ann
    assert w.characters["J1"].hp == 0
    assert "cripta" not in w.combats                   # combat ended
    assert any("Derrota" in r.text for r in replies)


def test_acting_cancels_pending_reminders():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    attack(w, "J1", "cripta", "goblin", now=0)
    combat.tick(w, 10)                                  # reminder 1 fired
    assert w.combats["cripta"].reminders == 1
    attack(w, "J1", "cripta", "goblin", now=12)                               # J1 acts -> new turn, reminders reset
    assert w.combats["cripta"].reminders == 0


# --- review regressions ------------------------------------------------

def test_dead_character_channel_action_is_ignored():
    w = _make_world([("J1", "Ann")], hit_chance=100, attack=5)
    w.characters["J1"].hp = 0
    attack(w, "J1", "cripta", "goblin", now=0)                                # !atacar on a channel
    assert "cripta" not in w.combats                    # the action never reached combat
    assert not w.running                                # ...and with its only member down,
    #                                                     the adventure ended in defeat


def test_dead_character_dm_action_gets_dead_message():
    w = _make_world([("J1", "Ann")], hit_chance=100)
    w.characters["J1"].hp = 0
    replies = dm(w, "J1", "estado")
    assert any("muerto" in r.text.lower() for r in replies)


def test_dead_character_can_create_a_new_one():
    w = _make_world([("J1", "Ann")], hit_chance=100)
    w.characters["J1"].hp = 0
    replies = dm(w, "J1", "crear Bob")
    assert "J1" in w.pending                             # creation started
    assert not any("ya tienes" in r.text.lower() for r in replies)


def test_fleeing_needs_an_active_destination():
    """`ir` mid-fight is now a flee ATTEMPT (hito 16 amendment), but the
    destination must still be an active room — you can't flee the crypt
    into the world; in a one-room chapter there is nowhere to run."""
    w = _make_world([("J1", "Ann")], hit_chance=0)
    attack(w, "J1", "cripta", "goblin", now=0)                                # combat active in cripta
    replies = dm(w, "J1", "ir tienda")
    assert any("No puedes ir" in r.text for r in replies)
    assert w.characters["J1"].location == "cripta"      # didn't move
    assert "J1" in w.combats["cripta"].order            # and is still in the fight


def test_walking_into_the_room_joins_the_fight():
    """Entering *is* entering the fight: you become targetable and get a turn
    without having to attack first."""
    w = _make_world([("J1", "Ann")], hit_chance=0)      # only J1 present at start
    attack(w, "J1", "cripta", "goblin", now=0)                                # combat starts [J1, goblin]
    bob = with_char(w, "J2", name="Bob", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J2", at="cripta")               # Bob walks into the crypt
    replies = combat.join_if_fighting(w, "J2", bob)
    assert "J2" in w.combats["cripta"].order            # in the order from the moment he arrives
    assert any("entra en la pelea" in r.text.lower() for r in replies)


def test_a_member_who_attacks_without_being_in_the_order_joins_it():
    w = _make_world([("J1", "Ann")], hit_chance=0)
    attack(w, "J1", "cripta", "goblin", now=0)                                # combat starts [J1, goblin]
    with_char(w, "J2", name="Bob", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J2")                            # admitted, but the fight had already begun
    replies = attack(w, "J2", "cripta", "goblin", now=0)
    assert "J2" in w.combats["cripta"].order
    assert any("no es tu turno" in r.text.lower() for r in replies)


def test_an_outsider_cannot_touch_an_adventures_creatures():
    """The roster is the gate: standing in a room you were never admitted to
    does not make its monsters yours to attack."""
    w = _make_world([("J1", "Ann")], hit_chance=100, attack=5)
    intruder = new_character("Nadie", w.campaign.character_start, seed=9)
    intruder.location, intruder.adventure = "cripta", ""     # never admitted
    w.characters["J9"] = intruder
    replies = attack(w, "J9", "cripta", "goblin", now=0)
    assert any("no hay" in r.text.lower() for r in replies)  # no target: not a member


def test_coarse_tick_fires_one_reminder_and_does_not_stick():
    w = _make_world([("J1", "Ann")], hit_chance=0, turn_limit=30)
    attack(w, "J1", "cripta", "goblin", now=0)                                # deadline 30
    r = combat.tick(w, 25)                              # remaining 5, past both thresholds
    assert any("quedan" in x.text for x in r)
    assert w.combats["cripta"].reminders == 2
