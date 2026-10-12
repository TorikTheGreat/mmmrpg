"""Equipment vs usables (Marco, 2026-09-24).

An item with a `slot` is worn: `equipar` puts it on (one per slot) and its
`bonus` counts while on — the sword's attack +4 adds to ATQ. Putting it on
in a fight is your turn's action, like drinking a potion.
"""

import pytest

from mmmrpg.engine.saves import restore, snapshot
from helpers import ch, content_of, dm, enter_adventure, new_world, texts, with_char


def _armed(w, node="J1", **kw):
    char = with_char(w, node, **kw)
    char.inventory.append("espada_corta")
    return char


def test_equipping_a_weapon_adds_its_damage_to_atq():
    w = new_world()
    char = _armed(w, location="plaza", attack=3)
    assert w.stat_of(char, "attack") == 3             # carried is not wielded
    out = texts(dm(w, "J1", "equipar espada"))
    assert "Te equipas con Espada corta (ATQ +4)" in out
    assert w.stat_of(char, "attack") == 7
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
    assert w.stat_of(char, "attack") == 3


def test_equipment_survives_a_save():
    w = new_world()
    _armed(w, location="plaza")
    dm(w, "J1", "equipar espada")
    w2 = restore(snapshot(w), content_of(w))
    assert w2.characters["J1"].equipped == {"arma": "espada_corta"}


def test_buying_equipment_says_how_to_wear_it():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    assert "equipar espada_corta" in texts(dm(w, "J1", "comprar espada"))


# --- general equipment: every read of a stat counts what is worn (2026-09-30) ----

def _wear(w, char, node="J1", slot="capa", **bonus):
    """Register a piece for `slot` (declaring the slot) with `bonus`, and put
    it on `char`."""
    from mmmrpg.engine.model import Item
    if slot not in w.campaign.equipment_slots:
        w.campaign.equipment_slots.append(slot)
    w.campaign.items[slot + "_x"] = Item(id=slot + "_x", name="Pieza", slot=slot, bonus=bonus)
    char.inventory.append(slot + "_x")
    dm(w, node, f"equipar {slot}_x")
    return w.campaign.items[slot + "_x"]


def test_stat_of_is_base_plus_everything_worn():
    w = new_world()
    char = _armed(w, location="plaza", attack=3, stealth=20)
    dm(w, "J1", "equipar espada")
    _wear(w, char, attack=1, stealth=-5)
    assert w.stat_of(char, "attack") == 3 + 4 + 1
    assert w.stat_of(char, "stealth") == 15
    assert char.attack == 3                         # the base is untouched


def test_the_sheet_shows_the_totals_and_what_is_worn():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=70, stealth=20, perception=30,
                     initiative=5)
    _wear(w, char, hit_chance=5, stealth=1, perception=2, initiative=3)
    status = texts(dm(w, "J1", "estado"))
    assert "PREC 75%" in status and "SIG 21" in status and "PCP 32" in status
    assert "INI 8" in status and "capa: Pieza" in status


def test_equipping_says_the_bonus_stat_by_stat():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    from mmmrpg.engine.model import Item
    w.campaign.equipment_slots.append("capa")
    w.campaign.items["capa_x"] = Item(id="capa_x", name="Capa", slot="capa",
                                      bonus={"stealth": 5, "perception": -2})
    char.inventory.append("capa_x")
    assert "Te equipas con Capa (SIG +5, PCP -2)." in texts(dm(w, "J1", "equipar capa"))
    w.campaign.items["gorro"] = Item(id="gorro", name="Gorro", slot="capa")
    char.inventory.append("gorro")
    assert texts(dm(w, "J1", "equipar gorro")) == "Te equipas con Gorro. Antes: Capa."


def test_hit_chance_worn_lands_the_blow():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0, attack=1)
    _wear(w, char, hit_chance=100)
    enter_adventure(w, "J1")
    assert "golpea" in texts(ch(w, "J1", char.location, "!atacar goblin"))


def test_initiative_worn_orders_the_fight(monkeypatch):
    w = new_world()
    j1 = with_char(w, "J1", name="Ana", location="plaza", hit_chance=0, initiative=0)
    j2 = with_char(w, "J2", name="Bea", location="plaza", hit_chance=0, initiative=0)
    _wear(w, j2, node="J2", initiative=50)
    enter_adventure(w, "J1")
    enter_adventure(w, "J2")
    assert j1.location == j2.location == "cripta"
    monkeypatch.setattr(type(w), "combat_roll", lambda self, sides: 1)
    ch(w, "J1", "cripta", "!atacar goblin")
    order = w.combats["cripta"].order
    assert order.index("J2") < order.index("J1")       # Bea's boots beat Ana's d20


def test_stealth_worn_hides_the_sneaker(monkeypatch):
    from mmmrpg.engine import stealth
    w = new_world()
    char = with_char(w, "J1", location="plaza", stealth=0)
    monkeypatch.setattr(type(w), "stealth_roll", lambda self, sides: 50)
    assert stealth.noticed(w, char, 10)                # 50 <= 50 + 10 - 0
    _wear(w, char, stealth=20)
    assert not stealth.noticed(w, char, 10)            # 50 > 50 + 10 - 20


def test_perception_worn_notices_the_sneaker(monkeypatch):
    w = new_world()
    watcher = with_char(w, "J2", name="Vigía", location="taberna", perception=0)
    with_char(w, "J1", name="Sombra", location="plaza", stealth=10)
    monkeypatch.setattr(type(w), "stealth_roll", lambda self, sides: 50)
    dm(w, "J1", "colarse taberna")
    assert "J2" not in w.characters["J1"].noticed_by   # 50 > 50 + 0 - 10
    dm(w, "J1", "ir plaza")
    _wear(w, watcher, node="J2", perception=20)
    dm(w, "J1", "colarse taberna")
    assert "J2" in w.characters["J1"].noticed_by       # 50 <= 50 + 20 - 10


def test_a_parley_check_rolls_with_what_you_wear(monkeypatch):
    """Resolves the backlog's question (Marco, 2026-09-30): the parley's
    ATQ is the one `estado` shows — with the weapon."""
    from mmmrpg.engine import interaction
    from mmmrpg.engine.model import InteractionOption
    w = new_world()
    char = _armed(w, location="plaza", attack=3)
    enter_adventure(w, "J1")
    goblin = w.running["cripta_del_goblin"].monsters["goblin"]
    option = InteractionOption(text="x", check_you="attack", check_vs="damage")
    # 50 + 3 - 3 = 50 without the sword, 54 with it: a roll of 52 tells them apart.
    monkeypatch.setattr(type(w), "dialogue_rng", lambda self: _Fixed(52))
    goblin.damage = 3
    assert not interaction._check_passes(w, char, "goblin", option)
    dm(w, "J1", "equipar espada")
    assert interaction._check_passes(w, char, "goblin", option)


class _Fixed:
    """A stand-in RNG whose every d100 is `n`."""
    def __init__(self, n):
        self.n = n

    def randint(self, a, b):
        return self.n


def test_a_save_refuses_a_worn_item_in_an_undeclared_slot():
    from mmmrpg.engine.errors import SaveError
    w = new_world()
    _armed(w, location="plaza")
    dm(w, "J1", "equipar espada")
    data = snapshot(w)
    data["characters"]["J1"]["equipped"] = {"cabeza": "espada_corta"}
    with pytest.raises(SaveError, match="slot 'cabeza'"):
        restore(data, content_of(w))
