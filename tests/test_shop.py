from pathlib import Path

from engine.dispatch import handle_message
from engine.loader import load_campaign
from engine.state import WorldState, new_character
from transport.base import Message

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN = ROOT / "content" / "poc_adventure.toml"


def _world_at_shop(node="J1", gold=100):
    campaign = load_campaign(CAMPAIGN)
    w = WorldState.new(campaign)
    c = new_character("Grognak", campaign.character_start, seed=1)
    c.gold = gold
    c.location = "tienda"          # the shop's location
    w.characters[node] = c
    return w, c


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


def test_inventory_shows_item_names_not_ids():
    w, _ = _world_at_shop(gold=20)
    _buy(w, "J1", "espada_corta")
    replies = handle_message(w, Message("J1", "dm", None, "DM", "inventario"))
    assert "Espada corta" in replies[0].text   # display name, not the raw id
