"""The item registry and the shops as content (Marco, 2026-09-30: items as a
general mechanic): `items/*.toml`, `[equipment] slots`, `[[shops]]` — every
reference to an item names a registered one, and what can't work is refused
by name at load, never discovered mid-game."""

import shutil

import pytest

from mmmrpg.engine.errors import ContentError
from mmmrpg.engine.loader import content_warnings, load_content, validate_content
from mmmrpg.engine.model import InteractionOption, Shop, ShopOffer
from helpers import CONTENT, fresh_content


def _demo(tmp_path):
    """A private copy of the demo campaign directory, to plant a defect in."""
    root = tmp_path / "c"
    shutil.copytree(CONTENT, root)
    return root


def _edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _add_items(root, toml):
    (root / "items" / "extra.toml").write_text(toml, encoding="utf-8")


def _load(root):
    return load_content(root / "campaign.toml")


# --- the registry -------------------------------------------------------------

def test_the_demo_registry_loads():
    c = fresh_content().campaign
    sword, potion = c.items["espada_corta"], c.items["pocion"]
    assert (sword.slot, sword.bonus, sword.use) == ("arma", {"attack": 4}, None)
    assert potion.use.effects == {"hp": "+6"} and potion.consumed
    assert potion.description                      # every item says what it is


def test_an_item_may_exist_without_being_sold(tmp_path):
    root = _demo(tmp_path)
    _add_items(root, '[[items]]\nid = "trofeo"\nname = "Trofeo"\n')
    c = _load(root)
    assert "trofeo" in c.campaign.items
    assert not any("trofeo" in o.item for s in c.campaign.shops.values() for o in s.sells)


BAD_ITEMS = [
    ("old shop fields", 'price = 3\nheal = 2\n', "unknown field"),
    ("bonus without slot", 'bonus = { attack = 1 }\n', "only counts while worn"),
    ("bonus to a stat equipment can't touch", 'slot = "arma"\nbonus = { gold = 1 }\n',
     "unknown stat"),
    ("a slot the campaign doesn't declare", 'slot = "cabeza"\n', "unknown slot"),
    ("worn and used", 'slot = "arma"\n[items.use]\neffects = { hp = "+1" }\n', "not both"),
    ("consumed not a bool", '[items.use]\nconsumed = "no"\n', "true or false"),
    ("use with an unknown field", '[items.use]\nheal = 3\n', "unsupported"),
    ("use with a bad effect", '[items.use]\neffects = { fuerza = "+1" }\n', "unknown stat"),
    ("use giving an unregistered item", '[items.use]\ngive_items = ["dragon"]\n',
     "unknown item 'dragon'"),
    ("use taking an unregistered item", '[items.use]\ntake_items = ["dragon"]\n',
     "unknown item 'dragon'"),
]


@pytest.mark.parametrize("what, extra, match", BAD_ITEMS, ids=[b[0] for b in BAD_ITEMS])
def test_a_broken_item_is_refused(tmp_path, what, extra, match):
    root = _demo(tmp_path)
    _add_items(root, '[[items]]\nid = "raro"\nname = "Raro"\n' + extra)
    with pytest.raises(ContentError, match=match):
        _load(root)


def test_an_item_id_registered_twice_is_refused(tmp_path):
    root = _demo(tmp_path)
    _add_items(root, '[[items]]\nid = "pocion"\n')
    with pytest.raises(ContentError, match="duplicate item id 'pocion'"):
        _load(root)


def test_equipment_slots_must_be_distinct(tmp_path):
    root = _demo(tmp_path)
    _edit(root / "campaign.toml", 'slots = ["arma"]', 'slots = ["arma", "arma"]')
    with pytest.raises(ContentError, match="distinct"):
        _load(root)


# --- shops ---------------------------------------------------------------------

def test_the_old_single_shop_is_refused_by_name(tmp_path):
    root = _demo(tmp_path)
    _edit(root / "campaign.toml", "[[shops]]", '[shop]\nlocation = "tienda"\n\n[[shops]]')
    with pytest.raises(ContentError, match="`\\[shop\\]` is gone"):
        _load(root)


SHOP = '\n[[shops]]\nid = "puesto"\nlocation = "plaza"\n'

BAD_SHOPS = [
    ("selling an unregistered item", SHOP + '[[shops.sells]]\nitem = "dragon"\nprice = 1\n',
     "unknown item 'dragon'"),
    ("buying an unregistered item", SHOP + '[[shops.buys]]\nitem = "dragon"\nprice = 1\n',
     "unknown item 'dragon'"),
    ("selling nothing and buying nothing", SHOP, "sells nothing and buys nothing"),
    ("an item listed twice", SHOP + '[[shops.sells]]\nitem = "pocion"\nprice = 1\n'
     '[[shops.sells]]\nitem = "pocion"\nprice = 2\n', "twice"),
    ("a negative price", SHOP + '[[shops.buys]]\nitem = "pocion"\nprice = -1\n',
     "negative"),
    ("a stock on what it buys", SHOP + '[[shops.buys]]\nitem = "pocion"\nprice = 1\n'
     'stock = 2\n', "unknown field"),
    ("a price that is no number", SHOP + '[[shops.sells]]\nitem = "pocion"\nprice = "x"\n',
     "integer"),
    ("two shops in one room", '\n[[shops]]\nid = "otra"\nlocation = "tienda"\n'
     '[[shops.buys]]\nitem = "pocion"\nprice = 1\n', "one shop per room"),
    ("a shop id twice", '\n[[shops]]\nid = "tienda_de_borin"\nlocation = "plaza"\n'
     '[[shops.buys]]\nitem = "pocion"\nprice = 1\n', "duplicate shop id"),
]


@pytest.mark.parametrize("what, extra, match", BAD_SHOPS, ids=[b[0] for b in BAD_SHOPS])
def test_a_broken_shop_is_refused(tmp_path, what, extra, match):
    root = _demo(tmp_path)
    path = root / "campaign.toml"
    path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")
    with pytest.raises(ContentError, match=match):
        _load(root)


def test_a_shop_stands_in_a_real_room_of_the_world_or_an_adventure():
    c = fresh_content()
    c.campaign.shops["mercader"] = Shop(id="mercader", location="patio",   # la bodega's
                                        sells=[ShopOffer(item="pocion", price=4)])
    validate_content(c)                                                  # fine
    c.campaign.shops["mercader"].location = "nada"
    with pytest.raises(ContentError, match="no room"):
        validate_content(c)


# --- every reference names a registered item ------------------------------------

def _opt(c):
    return c.npcs["borin"].dialogue.steps["mostrador"].options[0]


REFERENCES = [
    ("an option gives one", lambda c: _opt(c).give_items.append("dragon"), "give_items"),
    ("an option takes one", lambda c: _opt(c).take_items.append("dragon"), "take_items"),
    ("a creature drops one", lambda c: c.bestiary["goblin"].loot_items.append("dragon"),
     "loot_items"),
    ("an adventure's own creature drops one",
     lambda c: next(iter(c.adventures.values())).monsters.update(
         goblin=_with_loot(c.bestiary["goblin"], "dragon")), "loot_items"),
    ("a quest rewards one", lambda c: c.quests["el_favor_de_roque"].complete.give_items.append(
        "dragon"), "\\[complete\\]"),
]


def _with_loot(monster, item):
    from dataclasses import replace
    return replace(monster, loot_items=[item])


@pytest.mark.parametrize("what, mutate, match", REFERENCES, ids=[r[0] for r in REFERENCES])
def test_an_unregistered_item_is_refused_wherever_it_is_named(what, mutate, match):
    c = fresh_content()
    mutate(c)
    with pytest.raises(ContentError, match=match):
        validate_content(c)


def test_a_raid_takes_only_registered_items(tmp_path):
    root = _demo(tmp_path)
    _edit(root / "campaign.toml", 'amount = "2d4"', 'amount = "2d4"\ntake_items = ["dragon"]')
    with pytest.raises(ContentError, match="take_items"):
        _load(root)


# --- where take_items and hp may go ----------------------------------------------

def test_take_items_is_refused_where_nothing_can_be_retried(tmp_path):
    """`[abandon]` and a quest's `[complete]` can't be refused: a trade that
    falls short there would have nothing to fall back on."""
    root = _demo(tmp_path)
    _edit(root / "quests" / "el_favor_de_roque.toml", "\n[complete]",
          '\n[complete]\ntake_items = ["pocion"]')
    with pytest.raises(ContentError, match="take_items` is not allowed here"):
        _load(root)
    root = _demo(tmp_path / "2")
    path = root / "adventures" / "cripta_del_goblin.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[abandon]\ntake_items = ["pocion"]\n',
                    encoding="utf-8")
    with pytest.raises(ContentError, match="take_items` is not allowed here"):
        _load(root)


def test_an_origin_can_neither_take_items_nor_touch_hp(tmp_path):
    root = _demo(tmp_path)
    origin = root / "origins" / "mercenario.toml"
    _edit(origin, 'text = "Peleas hasta el final"',
          'text = "Peleas hasta el final"\n  take_items = ["pocion"]')
    with pytest.raises(ContentError, match="cannot take_items"):
        _load(root)
    root = _demo(tmp_path / "2")
    _edit(root / "origins" / "mercenario.toml", 'effects = { attack = "+2", max_hp = "+1d4" }',
          'effects = { attack = "+2", hp = "-1" }')
    with pytest.raises(ContentError, match="born at full hp"):
        _load(root)


def test_hp_is_an_effect_everywhere_effects_go(tmp_path):
    root = _demo(tmp_path)
    _edit(root / "quests" / "el_favor_de_roque.toml", 'effects = { gold = "+10" }',
          'effects = { gold = "+10", hp = "+2" }')
    path = root / "adventures" / "cripta_del_goblin.toml"
    path.write_text(path.read_text(encoding="utf-8") + '\n[abandon]\neffects = { hp = "-1d4" }\n',
                    encoding="utf-8")
    c = _load(root)
    assert c.quests["el_favor_de_roque"].complete.effects["hp"] == "+2"
    assert c.adventures["cripta_del_goblin"].on_abandon.effects == {"hp": "-1d4"}


# --- hygiene ---------------------------------------------------------------------

def _warnings(c):
    return content_warnings(c)


def test_the_demo_items_and_shops_warn_about_nothing():
    assert not [w for w in _warnings(fresh_content()) if "item" in w or "shop" in w]


def test_an_item_nobody_can_get_is_warned(tmp_path):
    root = _demo(tmp_path)
    _add_items(root, '[[items]]\nid = "reliquia"\n')
    assert any("item 'reliquia'" in w and "nobody can ever carry" in w
               for w in _warnings(_load(root)))


def test_a_slot_no_item_fills_is_warned():
    c = fresh_content()
    c.campaign.equipment_slots.append("cabeza")
    assert any("slot 'cabeza'" in w for w in _warnings(c))


def test_buying_for_more_than_it_sells_for_is_warned():
    c = fresh_content()
    shop = c.campaign.shops["tienda_de_borin"]
    shop.buys.append(ShopOffer(item="pocion", price=6))          # sold at 5
    assert any("prints gold" in w for w in _warnings(c))


def test_a_shop_whose_room_id_exists_twice_is_warned():
    c = fresh_content()
    c.campaign.shops["tienda_de_borin"].location = "plaza"
    c.adventures["cripta_del_goblin"].locations["plaza"] = \
        c.adventures["cripta_del_goblin"].locations["cripta"]
    assert any("opens in all of them" in w for w in _warnings(c))


def test_has_reads_the_registry():
    c = fresh_content()
    _opt(c).conditions.append("has.dragon")
    assert any("has.dragon" in w and "no such item" in w for w in _warnings(c))


def test_a_use_reads_and_raises_like_an_option():
    """Flags a `use` raises count as raisable; its conditions are checked."""
    c = fresh_content()
    c.campaign.items["pocion"].use.set_flags.append("bebio")
    c.campaign.items["pocion"].use.conditions.append("flag.nadie_lo_pone")
    _opt(c).conditions.append("flag.bebio")
    warned = _warnings(c)
    assert not any("flag.bebio" in w for w in warned)
    assert any("item 'pocion' [use]" in w and "nadie_lo_pone" in w for w in warned)


def test_a_use_message_over_one_packet_is_warned():
    c = fresh_content()
    c.campaign.items["pocion"].use = InteractionOption(text="", lore="x" * 200)
    assert any("item 'pocion' [use]" in w and "packet" in w for w in _warnings(c))


# --- the adversarial review (2026-09-30) -------------------------------------------

def test_a_prologue_ending_cannot_take_items(tmp_path):
    """Like its gifts: chaining only starts the prologue, so a payment
    there could be taken again and again."""
    root = _demo(tmp_path)
    _edit(root / "npcs" / "borin.toml", 'prologue = "la_bodega_del_cuervo"',
          'prologue = "la_bodega_del_cuervo"\n  take_items = ["pocion"]')
    with pytest.raises(ContentError, match="`prologue` option cannot carry"):
        _load(root)


def test_a_use_may_raise_an_adventure_flag(tmp_path):
    root = _demo(tmp_path)
    _add_items(root, '[[items]]\nid = "antorcha"\n[items.use]\n'
                     'set_adventure_flags = ["luz"]\n')
    assert _load(root).campaign.items["antorcha"].use.set_adventure_flags == ["luz"]


MISSHAPEN = [
    ("[[shops.buy]] typo", "campaign.toml", "[[shops.buys]]", "[[shops.buy]]",
     r"unknown field\(s\) \['buy'\]"),
    ("unknown shop field", "campaign.toml", 'id = "tienda_de_borin"\n',
     'id = "tienda_de_borin"\nstok = 3\n', r"unknown field\(s\) \['stok'\]"),
    ("[[item]] typo", "items/consumibles.toml", "[[items]]", "[[item]]",
     r"unknown top-level key\(s\) \['item'\]"),
    ("[items] as a table", "items/consumibles.toml", "[[items]]", "[items]",
     "`items` must be an array"),
    ("an empty use block", "items/consumibles.toml", 'effects = { hp = "+6" }',
     "consumed = true", "does nothing"),
    ("an id that is no string", "items/consumibles.toml", 'id = "pocion"', "id = 5",
     "id must be"),
    ("an id with a space", "items/consumibles.toml", 'id = "pocion"', 'id = "poción fuerte"',
     "id must be"),
    ("a float price", "campaign.toml", "price = 10", "price = 10.5", "without decimals"),
    ("a float stock", "campaign.toml", "stock = 1", "stock = 1.5", "without decimals"),
    ("a float bonus", "items/equipo.toml", "bonus = { attack = 4 }",
     "bonus = { attack = 4.7 }", "without decimals"),
]


@pytest.mark.parametrize("what, rel, old, new, match", MISSHAPEN,
                         ids=[m[0] for m in MISSHAPEN])
def test_misshapen_content_is_refused_by_name(tmp_path, what, rel, old, new, match):
    root = _demo(tmp_path)
    _edit(root / rel, old, new)
    with pytest.raises(ContentError, match=match):
        _load(root)


def test_shops_as_a_table_is_refused_by_name(tmp_path):
    root = _demo(tmp_path)
    path = root / "campaign.toml"
    text = path.read_text(encoding="utf-8").split("[[shops]]")[0]
    path.write_text(text + '[shops]\nid = "x"\nlocation = "tienda"\n', encoding="utf-8")
    with pytest.raises(ContentError, match="`shops` must be an array"):
        _load(root)


def test_sells_as_a_list_of_ids_is_refused_by_name(tmp_path):
    root = _demo(tmp_path)
    path = root / "campaign.toml"
    path.write_text(path.read_text(encoding="utf-8") + SHOP + 'sells = ["pocion"]\n',
                    encoding="utf-8")
    with pytest.raises(ContentError, match="sells.*a table"):
        _load(root)


def test_two_items_with_one_name_are_warned():
    from mmmrpg.engine.model import Item
    c = fresh_content()
    c.campaign.items["pocion_grande"] = Item(id="pocion_grande", name="Poción")
    c.campaign.shops["tienda_de_borin"].sells.append(ShopOffer(item="pocion_grande", price=9))
    assert any("'pocion_grande'" in w and "same name" in w for w in _warnings(c))


def test_a_shelf_with_stock_zero_is_no_source():
    c = fresh_content()
    c.campaign.shops["tienda_de_borin"].sells[0].stock = 0         # the sword
    assert any("item 'espada_corta'" in w and "nobody can ever carry" in w
               for w in _warnings(c))


def test_a_shop_listing_that_overflows_the_room_is_warned():
    c = fresh_content()
    from mmmrpg.engine.model import Item
    for i in range(4):
        iid = f"cachivache_numero_{i}"
        c.campaign.items[iid] = Item(id=iid, name=f"Cachivache número {i}")
        c.campaign.shops["tienda_de_borin"].sells.append(ShopOffer(item=iid, price=100))
    assert any("shop 'tienda_de_borin' (room 'tienda')" in w and "listing" in w
               for w in _warnings(c))
