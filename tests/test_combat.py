from pathlib import Path

from engine.dispatch import handle_message
from engine.loader import load_campaign
from engine.state import WorldState, new_character
from transport.base import Message

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN = ROOT / "content" / "poc_adventure.toml"


def _world_in_dungeon(node="J1", *, hit_chance=100, attack=5, gold=0, world_seed=0):
    campaign = load_campaign(CAMPAIGN)
    w = WorldState.new(campaign, world_seed=world_seed)
    c = new_character("Grognak", campaign.character_start, seed=1)
    c.location = "cripta"        # where the goblin stands
    c.hit_chance = hit_chance
    c.attack = attack
    c.gold = gold
    w.characters[node] = c
    return w, c


def _attack(w, target="goblin", node="J1"):
    return handle_message(w, Message(node, "channel", "cripta", None, f"!atacar {target}"))


def test_hit_damages_the_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=5)
    replies = _attack(w)
    assert w.monsters["goblin"].hp == 5          # 10 - 5
    assert replies[0].kind == "channel" and "golpea" in replies[0].text


def test_miss_does_no_damage():
    w, _ = _world_in_dungeon(hit_chance=0)
    _attack(w)
    assert w.monsters["goblin"].hp == 10
    assert w.monsters["goblin"].alive


def test_kill_awards_loot_and_marks_dead():
    w, c = _world_in_dungeon(hit_chance=100, attack=5, gold=0)
    _attack(w)                                   # 10 -> 5
    replies = _attack(w)                         # 5 -> 0, dies
    goblin = w.monsters["goblin"]
    assert goblin.hp == 0 and not goblin.alive
    assert c.gold == 7                           # loot_gold
    texts = " ".join(r.text for r in replies)
    assert "cae" in texts and "recoge" in texts


def test_cannot_attack_a_dead_monster():
    w, _ = _world_in_dungeon(hit_chance=100, attack=100)   # one-shot
    _attack(w)                                   # goblin dies
    replies = _attack(w)                         # attack again
    assert "no hay" in replies[0].text.lower()


def test_no_target_when_monster_is_elsewhere():
    w, c = _world_in_dungeon()
    c.location = "plaza"                          # goblin is in cripta, not here
    replies = handle_message(w, Message("J1", "channel", "plaza", None, "!atacar goblin"))
    assert "no hay" in replies[0].text.lower()
    assert w.monsters["goblin"].hp == 10          # untouched


def test_combat_is_reproducible_for_a_world_seed():
    # a hit_chance that both hits and misses, so the seeded rolls matter
    def run(seed):
        w, _ = _world_in_dungeon(hit_chance=60, attack=1, world_seed=seed)
        for _ in range(5):
            _attack(w)
        return w.monsters["goblin"].hp
    assert run(123) == run(123)   # same world seed -> identical outcome
