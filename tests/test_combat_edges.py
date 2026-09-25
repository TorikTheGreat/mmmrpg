"""Combat paths no test walked (coverage + mutmut, 2026-09-24)."""

from engine import combat
from engine.dispatch import handle_message
from engine.state import CombatState, MonsterInstance
from helpers import enter_adventure, new_world, with_char
from transport.base import Message

GHOST = 200


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _crypt_fight(w):
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    _ch(w, "J1", "cripta", "!atacar goblin")
    return w.running["cripta_del_goblin"]


def test_an_ambush_that_kills_the_last_creature_wins_the_fight():
    w = new_world()
    inst = _crypt_fight(w)
    inst.monsters["goblin"].hp = 0                   # the goblin fell meanwhile
    inst.monsters["rata"] = MonsterInstance(id="rata", name="Rata", hp=1, location="cripta",
                                            damage=1, hit_chance=0, loot_gold=0)
    w.combats["cripta"].order.append("rata")
    sneaker = with_char(w, "J2", name="Sombra", location="plaza", stealth=GHOST,
                        hit_chance=100, attack=5)
    enter_adventure(w, "J2")
    sneaker.location, sneaker.sneaking = "cripta", True
    _ch(w, "J2", "cripta", "!atacar rata")
    assert not inst.monsters["rata"].alive
    assert "cripta" not in w.combats                  # victory ended it


def test_a_creature_without_loot_drops_nothing():
    w = new_world()
    w.bestiary["goblin"].loot_gold = 0
    with_char(w, "J1", location="plaza", hit_chance=100, attack=100, gold=3)
    enter_adventure(w, "J1")
    out = _ch(w, "J1", "cripta", "!atacar goblin")
    assert w.characters["J1"].gold == 3
    assert not any(" recoge " in r.text for r in out)


def test_removing_someone_after_the_current_turn_keeps_the_pointer():
    fight = CombatState(location="x", order=["a", "b", "m"], current=0)
    combat.remove_combatant(fight, "b")
    assert fight.order == ["a", "m"] and fight.current == 0
    combat.remove_combatant(fight, "a")
    assert fight.order == ["m"] and fight.current == -1   # the round goes on from m


def test_rearm_walks_past_a_turn_that_is_not_a_live_player():
    w = new_world()
    _crypt_fight(w)
    fight = w.combats["cripta"]
    fight.current = fight.order.index("goblin")      # as a hand-edited save
    out = combat.rearm(w, 100.0)
    assert fight.order[fight.current] == "J1"
    assert any("Turno" in r.text for r in out)


def test_a_monsters_turn_never_times_out():
    w = new_world()
    _crypt_fight(w)
    fight = w.combats["cripta"]
    fight.current = fight.order.index("goblin")
    fight.deadline = 0.0
    assert combat.tick(w, 10**6) == []


def test_fleeing_while_a_friend_stays_passes_the_turn():
    w = new_world()
    with_char(w, "J1", name="Rata", location="plaza", stealth=GHOST, hit_chance=100, attack=1)
    with_char(w, "J2", name="Otro", location="plaza", hit_chance=100, attack=1)
    for n in ("J1", "J2"):
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    _ch(w, "J1", "patio", "!atacar bandido")
    fight = w.combats["patio"]
    fight.current = fight.order.index("J1")
    out = handle_message(w, Message("J1", "dm", None, "DM", "ir bodega"))
    assert w.characters["J1"].location == "bodega"
    assert "patio" in w.combats and "J1" not in fight.order
    assert fight.order[fight.current] == "J2"
    assert any("Turno de Otro" in r.text for r in out)


def test_a_pounce_joins_a_running_fight():
    w = new_world()
    _crypt_fight(w)
    fight = w.combats["cripta"]
    w.bestiary["goblin"].hit_chance = 100
    newcomer = with_char(w, "J2", name="Sombra", location="plaza")
    enter_adventure(w, "J2")
    newcomer.location = "cripta"
    hp0 = newcomer.hp
    out = combat.pounce(w, "J2", newcomer, "goblin", 0.0)
    assert "J2" in fight.order
    assert newcomer.hp < hp0
    assert out


def test_a_pounce_by_a_dead_creature_does_nothing():
    w = new_world()
    inst = _crypt_fight(w)
    inst.monsters["goblin"].hp = 0
    assert combat.pounce(w, "J1", w.characters["J1"], "goblin", 0.0) == []
