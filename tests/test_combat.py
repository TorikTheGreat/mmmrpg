"""Attack resolution: seeded rolls, damage, death flags and loot — plus the
fight's edges: ambushes, empty loot, the turn pointer as combatants leave,
and creatures that pounce on a running fight."""

from helpers import attack, ch, dm, enter_adventure, new_world, with_char
from mmmrpg.engine.state import CombatState, MonsterInstance
from mmmrpg.engine import combat


def goblin_of(world):
    """The goblin in play — creatures live in the running adventure, not the world."""
    return world.running["cripta_del_goblin"].monsters["goblin"]


def _world_in_dungeon(node="J1", *, hit_chance=100, attack=5, gold=0, world_seed=0):
    """Inside the running adventure, in the room where the goblin stands."""
    w = new_world(world_seed=world_seed)
    c = with_char(w, node, location="plaza",
                  hit_chance=hit_chance, attack=attack, gold=gold)
    enter_adventure(w, node)      # admitted -> relocated into the crypt
    return w, c


def test_hit_damages_the_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=5)
    replies = attack(w, "J1", "cripta", "goblin")
    assert goblin_of(w).hp == 5          # 10 - 5
    assert replies[0].kind == "channel" and "golpea" in replies[0].text


def test_miss_does_no_damage():
    w, _ = _world_in_dungeon(hit_chance=0)
    attack(w, "J1", "cripta", "goblin")
    assert goblin_of(w).hp == 10
    assert goblin_of(w).alive


def test_kill_awards_loot_and_marks_dead():
    w, c = _world_in_dungeon(hit_chance=100, attack=5, gold=0)
    goblin = goblin_of(w)                        # grab it before its death ends the adventure
    attack(w, "J1", "cripta", "goblin")                                   # 10 -> 5
    replies = attack(w, "J1", "cripta", "goblin")                         # 5 -> 0, dies
    assert goblin.hp == 0 and not goblin.alive
    assert c.gold == 7                           # loot_gold
    texts = " ".join(r.text for r in replies)
    assert "cae" in texts and "recoge" in texts
    assert not w.running                         # its death raised the flag that ended the adventure


def test_cannot_attack_a_dead_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=100)   # one-shot
    # keep the adventure running, so we can swing at the corpse instead of being sent home
    w.running["cripta_del_goblin"].adventure.chapters["descenso"].paths = []
    attack(w, "J1", "cripta", "goblin")                                   # goblin dies
    replies = attack(w, "J1", "cripta", "goblin")                         # attack again
    assert "no hay" in replies[0].text.lower()


def test_no_target_when_monster_is_elsewhere():
    w, c = _world_in_dungeon()
    c.location = "plaza"                          # goblin is in cripta, not here
    replies = ch(w, "J1", "plaza", "!atacar goblin")
    assert "no hay" in replies[0].text.lower()
    assert goblin_of(w).hp == 10          # untouched


def test_combat_is_reproducible_for_a_world_seed():
    # a hit_chance that both hits and misses, so the seeded rolls matter
    def run(seed):
        w, _ = _world_in_dungeon(hit_chance=60, attack=1, world_seed=seed)
        for _ in range(5):
            attack(w, "J1", "cripta", "goblin")
        return goblin_of(w).hp
    assert run(123) == run(123)   # same world seed -> identical outcome


# --- edges: ambushes, loot, the turn pointer, pounces ------------------------

GHOST = 200


def _crypt_fight(w):
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    ch(w, "J1", "cripta", "!atacar goblin")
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
    ch(w, "J2", "cripta", "!atacar rata")
    assert not inst.monsters["rata"].alive
    assert "cripta" not in w.combats                  # victory ended it


def test_a_creature_without_loot_drops_nothing():
    w = new_world()
    w.bestiary["goblin"].loot_gold = 0
    with_char(w, "J1", location="plaza", hit_chance=100, attack=100, gold=3)
    enter_adventure(w, "J1")
    out = ch(w, "J1", "cripta", "!atacar goblin")
    assert w.characters["J1"].gold == 3
    assert not any(" recoge " in r.text for r in out)


def test_leaving_a_fight_keeps_the_turn_on_whoever_holds_it():
    w = new_world()
    for n in ("a", "b", "c"):
        with_char(w, n, name=n, location="plaza")
        enter_adventure(w, n)
    fight = CombatState(location="cripta", order=["a", "b", "c", "goblin"], current=0,
                        adventure="cripta_del_goblin")
    w.combats["cripta"] = fight
    assert combat.leave_fight(w, fight, "b", 0.0) == []    # after the current turn
    assert fight.order == ["a", "c", "goblin"] and fight.order[fight.current] == "a"
    combat.leave_fight(w, fight, "a", 0.0)                 # the one holding the turn
    assert fight.order == ["c", "goblin"] and fight.order[fight.current] == "c"


def test_a_death_that_empties_a_fight_order_is_harmless():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    w.combats["cripta"] = CombatState(location="cripta", order=["J1"],
                                      adventure="cripta_del_goblin")
    w.characters["J1"].hp = 0
    dm(w, "J1", "crear Otra")
    fight = w.combats.get("cripta")
    assert fight is None or "J1" not in fight.order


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
    ch(w, "J1", "patio", "!atacar bandido")
    fight = w.combats["patio"]
    fight.current = fight.order.index("J1")
    out = dm(w, "J1", "ir bodega")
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
