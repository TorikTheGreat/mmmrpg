"""The buy flow: presence required, stock and gold enforced, errors readable."""

from engine.dispatch import handle_message
from helpers import dm, new_world, texts, with_char
from engine.message import Message


def _world_at_shop(node="J1", gold=100):
    w = new_world()
    return w, with_char(w, node, location="tienda", gold=gold)   # the shop's location


def _buy(w, node, item):
    return handle_message(w, Message(node, "dm", None, "DM", f"comprar {item}"))


def test_buy_adds_item_and_deducts_gold_and_stock():
    w, c = _world_at_shop(gold=20)
    replies = _buy(w, "J1", "espada_corta")
    assert "espada_corta" in c.inventory
    assert c.gold == 10                       # 20 - 10
    assert w.shop_stock["espada_corta"] == 0  # was 1
    assert "Compras" in replies[0].text


def test_buy_out_of_stock():
    w, c = _world_at_shop(gold=100)
    _buy(w, "J1", "espada_corta")             # stock 1 -> 0
    replies = _buy(w, "J1", "espada_corta")   # now sold out
    assert "agotad" in replies[0].text.lower()
    assert c.inventory.count("espada_corta") == 1


def test_buy_not_enough_gold():
    w, c = _world_at_shop(gold=3)
    replies = _buy(w, "J1", "pocion")         # costs 5
    assert "pocion" not in c.inventory and c.gold == 3
    assert "no te alcanza" in replies[0].text.lower()


def test_buy_unknown_item():
    w, _ = _world_at_shop()
    replies = _buy(w, "J1", "dragon")
    assert "no existe" in replies[0].text.lower()


def test_buy_requires_being_at_the_shop():
    w, c = _world_at_shop()
    c.location = "plaza"                       # not at the shop
    replies = _buy(w, "J1", "pocion")
    assert "tienda" in replies[0].text.lower() and "pocion" not in c.inventory


def test_look_shows_the_wares():
    w, _ = _world_at_shop()
    replies = handle_message(w, Message("J1", "dm", None, "DM", "mirar"))
    text = replies[0].text
    assert "Espada corta" in text and "espada_corta" in text and "[x1]" in text


def test_inventory_shows_the_name_and_the_id_to_type():
    w, _ = _world_at_shop(gold=20)
    _buy(w, "J1", "espada_corta")
    replies = handle_message(w, Message("J1", "dm", None, "DM", "inventario"))
    assert "Espada corta (espada_corta)" in replies[0].text


def test_buying_takes_exactly_the_price_and_one_from_stock():
    w = new_world()
    char = with_char(w, "J1", location="tienda", gold=10)       # the sword costs 10
    stock = w.shop_stock["espada_corta"]
    dm(w, "J1", "comprar espada")
    assert char.gold == 0 and "espada_corta" in char.inventory
    assert w.shop_stock["espada_corta"] == stock - 1


def test_buying_the_last_one_leaves_none():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    with_char(w, "J2", location="tienda", gold=50)
    w.shop_stock["espada_corta"] = 1
    dm(w, "J1", "comprar espada")
    assert "espada_corta" not in w.characters["J2"].inventory
    assert "Espada corta" in texts(dm(w, "J2", "comprar espada"))
    assert w.characters["J2"].gold == 50
