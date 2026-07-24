"""Attack resolution: seeded rolls, damage, death flags and loot."""

from engine.dispatch import handle_message
from helpers import enter_adventure, new_world, with_char
from transport.base import Message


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


def _attack(w, target="goblin", node="J1"):
    return handle_message(w, Message(node, "channel", "cripta", None, f"!atacar {target}"))


def test_hit_damages_the_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=5)
    replies = _attack(w)
    assert goblin_of(w).hp == 5          # 10 - 5
    assert replies[0].kind == "channel" and "golpea" in replies[0].text


def test_miss_does_no_damage():
    w, _ = _world_in_dungeon(hit_chance=0)
    _attack(w)
    assert goblin_of(w).hp == 10
    assert goblin_of(w).alive


def test_kill_awards_loot_and_marks_dead():
    w, c = _world_in_dungeon(hit_chance=100, attack=5, gold=0)
    goblin = goblin_of(w)                        # grab it before its death ends the adventure
    _attack(w)                                   # 10 -> 5
    replies = _attack(w)                         # 5 -> 0, dies
    assert goblin.hp == 0 and not goblin.alive
    assert c.gold == 7                           # loot_gold
    texts = " ".join(r.text for r in replies)
    assert "cae" in texts and "recoge" in texts
    assert not w.running                         # its death raised the flag that ended the adventure


def test_cannot_attack_a_dead_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=100)   # one-shot
    # keep the adventure running, so we can swing at the corpse instead of being sent home
    w.running["cripta_del_goblin"].adventure.chapters["descenso"].paths = []
    _attack(w)                                   # goblin dies
    replies = _attack(w)                         # attack again
    assert "no hay" in replies[0].text.lower()


def test_no_target_when_monster_is_elsewhere():
    w, c = _world_in_dungeon()
    c.location = "plaza"                          # goblin is in cripta, not here
    replies = handle_message(w, Message("J1", "channel", "plaza", None, "!atacar goblin"))
    assert "no hay" in replies[0].text.lower()
    assert goblin_of(w).hp == 10          # untouched


def test_combat_is_reproducible_for_a_world_seed():
    # a hit_chance that both hits and misses, so the seeded rolls matter
    def run(seed):
        w, _ = _world_in_dungeon(hit_chance=60, attack=1, world_seed=seed)
        for _ in range(5):
            _attack(w)
        return goblin_of(w).hp
    assert run(123) == run(123)   # same world seed -> identical outcome
