"""Items gained and lost in the world (Marco, 2026-09-30): a creature's
`loot_items` go to whoever lands the killing blow, like its gold; a raid's
`take_items` take one copy of each listed item a robbed victim carries —
what they wear included (the last copy leaving takes it off)."""

from mmmrpg.engine import raids
from helpers import attack, enter_adventure, new_world, texts, with_char


def test_the_killing_blow_picks_up_the_loot_items():
    w = new_world()
    w.bestiary["goblin"].loot_items = ["pocion", "pocion"]
    char = with_char(w, "J1", location="plaza", hit_chance=100, attack=100)
    enter_adventure(w, "J1")
    out = attack(w, "J1", "cripta", "goblin")
    assert char.inventory.count("pocion") == 2
    assert any(r.kind == "channel" and r.text == "Grognak recoge: Poción (pocion) x2."
               for r in out)


def test_only_the_killer_gets_the_loot():
    w = new_world()
    w.bestiary["goblin"].loot_items = ["pocion"]
    killer = with_char(w, "J1", name="Ana", location="plaza", hit_chance=100, attack=100)
    other = with_char(w, "J2", name="Bea", location="plaza", hit_chance=0)
    enter_adventure(w, "J2")
    enter_adventure(w, "J1")
    attack(w, "J1", killer.location, "goblin")
    assert killer.inventory == ["pocion"] and other.inventory == []


def _robbing(w, take, chance=100):
    raid = w.campaign.raids[0]
    raid.chance = chance
    raid.take_items = take
    return raid


def test_a_raid_takes_one_copy_of_each_listed_item_it_finds():
    w = new_world(world_seed=3)
    raid = _robbing(w, ["pocion", "espada_corta"])
    char = with_char(w, "J1", location="plaza", gold=0)
    char.inventory += ["pocion", "pocion"]
    out = raids.force(w, raid.id, now=0.0)
    assert char.inventory == ["pocion"]                 # one copy; no sword to take
    assert any(r.kind == "dm" and r.text == "Te quitan Poción (pocion)." for r in out)


def test_a_raid_takes_gold_and_items_together():
    w = new_world(world_seed=3)
    raid = _robbing(w, ["pocion"])
    char = with_char(w, "J1", location="plaza", gold=30)
    char.inventory.append("pocion")
    out = texts(raids.force(w, raid.id, now=0.0))
    taken = 30 - char.gold
    assert taken > 0 and char.inventory == []
    assert f"Te quitan {taken}o, Poción (pocion)." in out


def test_a_raid_takes_what_you_wear_off_your_back():
    w = new_world(world_seed=3)
    raid = _robbing(w, ["espada_corta"])
    char = with_char(w, "J1", location="plaza", gold=0, attack=3)
    char.inventory.append("espada_corta")
    char.equipped["arma"] = "espada_corta"
    out = texts(raids.force(w, raid.id, now=0.0))
    assert char.inventory == [] and char.equipped == {}
    assert w.stat_of(char, "attack") == 3
    assert "Ya no usas: Espada corta (espada_corta)." in out      # and told so


def test_nothing_to_take_is_no_robbery():
    w = new_world(world_seed=3)
    raid = _robbing(w, ["pocion"])
    with_char(w, "J1", location="plaza", gold=0)
    out = raids.force(w, raid.id, now=0.0)
    assert not any(r.kind == "dm" for r in out)         # the band passed; nothing was lost
