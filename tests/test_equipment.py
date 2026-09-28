"""Equipment vs usables (Marco, 2026-09-24).

An item with a `slot` is worn: `equipar` puts it on (one per slot) and it
acts while on — a weapon's `damage` adds to ATQ. Putting it on in a fight
is your turn's action, like drinking a potion.
"""

import pytest

from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.saves import restore, snapshot
from helpers import CAMPAIGN, ch, content_of, dm, enter_adventure, new_world, texts, with_char


def _armed(w, node="J1", **kw):
    char = with_char(w, node, **kw)
    char.inventory.append("espada_corta")
    return char


def test_equipping_a_weapon_adds_its_damage_to_atq():
    w = new_world()
    char = _armed(w, location="plaza", attack=3)
    assert w.attack_of(char) == 3                     # carried is not wielded
    out = texts(dm(w, "J1", "equipar espada"))
    assert "Te equipas con Espada corta (daño +4)" in out
    assert w.attack_of(char) == 7
    status = texts(dm(w, "J1", "estado"))
    assert "ATQ 7" in status and "arma: Espada corta" in status
    assert "Espada corta (espada_corta, en uso)" in texts(dm(w, "J1", "inventario"))


def test_the_weapon_hits_harder_in_a_fight():
    w = new_world()
    char = _armed(w, location="plaza", attack=1, hit_chance=100)
    dm(w, "J1", "equipar espada")
    enter_adventure(w, "J1")
    out = texts(ch(w, "J1", char.location, "!atacar goblin"))
    assert "5" in out                                 # 1 ATQ + 4 of the sword


def test_equipping_twice_and_non_equipment_are_refused():
    w = new_world()
    char = _armed(w, location="plaza")
    char.inventory.append("pocion")
    dm(w, "J1", "equipar espada")
    assert "Ya tienes equipado" in texts(dm(w, "J1", "equipar espada"))
    assert "no es equipo" in texts(dm(w, "J1", "equipar pocion"))
    assert "no llevas" in texts(dm(w, "J1", "equipar escudo"))


def test_equipping_in_a_fight_is_your_turn():
    w = new_world()
    char = _armed(w, location="plaza", hit_chance=100)
    enter_adventure(w, "J1")
    ch(w, "J1", char.location, "!atacar goblin")
    fight = w.combats.get(char.location)
    if fight is None:
        pytest.skip("the first blow ended the fight")
    fight.current = fight.order.index("goblin")
    assert "no es tu turno" in texts(ch(w, "J1", char.location, "!equipar espada"))
    assert not char.equipped
    fight.current = fight.order.index("J1")
    out = ch(w, "J1", char.location, "!equipar espada")
    assert any(r.kind == "channel" and "se equipa con Espada corta" in r.text for r in out)
    # the turn was spent: the goblin acted before J1's turn came back
    assert "goblin" in texts(out[1:]).lower()


def test_an_item_that_leaves_the_inventory_stops_counting():
    w = new_world()
    char = _armed(w, location="plaza", attack=3)
    dm(w, "J1", "equipar espada")
    char.inventory.remove("espada_corta")
    assert w.attack_of(char) == 3


def test_equipment_survives_a_save():
    w = new_world()
    _armed(w, location="plaza")
    dm(w, "J1", "equipar espada")
    w2 = restore(snapshot(w), content_of(w))
    assert w2.characters["J1"].equipped == {"arma": "espada_corta"}


@pytest.mark.parametrize("extra, match", [
    ('damage = 3\n', "only works on equipment"),
    ('slot = "cabeza"\n', "unknown slot"),
    ('slot = "arma"\nheal = 2\n', "not both"),
    ('slot = "arma"\ndamage = 0\n', "positive"),
])
def test_equipment_content_is_checked(tmp_path, extra, match):
    from mmmrpg.engine.loader import load_campaign
    src = CAMPAIGN.read_text().replace(
        'id = "pocion"\n', 'id = "raro"\n  name = "Raro"\n  price = 1\n' + extra
        + '\n  [[shop.items]]\n  id = "pocion"\n', 1)
    bad = tmp_path / "c.toml"
    bad.write_text(src)
    with pytest.raises(ContentError, match=match):
        load_campaign(bad)


def test_buying_equipment_says_how_to_wear_it():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    assert "equipar espada_corta" in texts(dm(w, "J1", "comprar espada"))
