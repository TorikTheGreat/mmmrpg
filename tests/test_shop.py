"""The buy flow: presence required, stock and gold enforced, errors readable."""

from helpers import dm, new_world, texts, with_char


def _world_at_shop(node="J1", gold=100):
    w = new_world()
    return w, with_char(w, node, location="tienda", gold=gold)   # the shop's location


def _buy(w, node, item):
    return dm(w, node, f"comprar {item}")


def test_buy_adds_item_and_deducts_gold_and_stock():
    w, c = _world_at_shop(gold=20)
    replies = _buy(w, "J1", "espada_corta")
    assert "espada_corta" in c.inventory
    assert c.gold == 10                       # 20 - 10
    assert w.shop_stock["tienda_de_borin"]["espada_corta"] == 0  # was 1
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
    replies = dm(w, "J1", "mirar")
    text = replies[0].text
    assert "Espada corta" in text and "espada_corta" in text and "[x1]" in text


def test_inventory_shows_the_name_and_the_id_to_type():
    w, _ = _world_at_shop(gold=20)
    _buy(w, "J1", "espada_corta")
    replies = dm(w, "J1", "inventario")
    assert "Espada corta (espada_corta)" in replies[0].text


def test_buying_takes_exactly_the_price_and_one_from_stock():
    w = new_world()
    char = with_char(w, "J1", location="tienda", gold=10)       # the sword costs 10
    stock = w.shop_stock["tienda_de_borin"]["espada_corta"]
    dm(w, "J1", "comprar espada")
    assert char.gold == 0 and "espada_corta" in char.inventory
    assert w.shop_stock["tienda_de_borin"]["espada_corta"] == stock - 1


def test_buying_the_last_one_leaves_none():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    with_char(w, "J2", location="tienda", gold=50)
    w.shop_stock["tienda_de_borin"]["espada_corta"] = 1
    dm(w, "J1", "comprar espada")
    assert "espada_corta" not in w.characters["J2"].inventory
    assert "Espada corta" in texts(dm(w, "J2", "comprar espada"))
    assert w.characters["J2"].gold == 50


# --- several shops, and selling (Marco, 2026-09-30) ----------------------------

def _second_shop(w, location="taberna", **kw):
    """Roque's counter in the tavern: sells potions dearer, buys them cheap."""
    from mmmrpg.engine.model import Shop, ShopOffer
    shop = Shop(id="barra_de_roque", location=location,
                sells=kw.get("sells", [ShopOffer(item="pocion", price=7, stock=1)]),
                buys=kw.get("buys", [ShopOffer(item="pocion", price=2)]))
    w.campaign.shops[shop.id] = shop
    from mmmrpg.engine.state import initial_stock
    w.shop_stock[shop.id] = initial_stock(shop)
    return shop


def test_each_shop_sells_its_own_wares_at_its_own_price_and_stock():
    w = new_world()
    _second_shop(w)
    c = with_char(w, "J1", location="taberna", gold=20)
    assert "Poción (pocion): 7o [x1]" in texts(dm(w, "J1", "mirar"))
    assert "no existe" in texts(dm(w, "J1", "comprar espada"))   # not sold HERE
    dm(w, "J1", "comprar pocion")
    assert c.gold == 13 and w.shop_stock["barra_de_roque"]["pocion"] == 0
    assert w.shop_stock["tienda_de_borin"]["pocion"] == 3          # the other shelf untouched
    assert "agotado" in texts(dm(w, "J1", "comprar pocion"))


def test_selling_pays_the_shops_price_and_takes_one_copy():
    w = new_world()
    _second_shop(w)
    c = with_char(w, "J1", location="taberna", gold=0)
    c.inventory += ["pocion", "pocion"]
    out = texts(dm(w, "J1", "vender Poción"))
    assert out == "Vendes Poción por 2o. Tienes 2o."
    assert c.inventory == ["pocion"] and c.gold == 2


def test_selling_restocks_a_shelf_that_sells_it_too():
    w = new_world()
    _second_shop(w)
    c = with_char(w, "J1", location="taberna", gold=10)
    dm(w, "J1", "comprar pocion")
    assert w.shop_stock["barra_de_roque"]["pocion"] == 0
    dm(w, "J1", "vender pocion")
    assert w.shop_stock["barra_de_roque"]["pocion"] == 1 and c.gold == 5


def test_selling_what_the_shop_does_not_buy_is_refused():
    w = new_world()
    _second_shop(w)
    c = with_char(w, "J1", location="taberna", gold=0)
    c.inventory.append("espada_corta")
    assert "aquí no compran Espada corta" in texts(dm(w, "J1", "vender espada"))
    assert c.inventory == ["espada_corta"] and c.gold == 0


def test_selling_what_you_do_not_carry_or_where_there_is_no_shop():
    w = new_world()
    c = with_char(w, "J1", location="tienda", gold=0)
    assert "no llevas «espada»" in texts(dm(w, "J1", "vender espada"))
    c.location = "plaza"
    c.inventory.append("espada_corta")
    assert "aquí no hay tienda" in texts(dm(w, "J1", "vender espada"))
    assert c.inventory == ["espada_corta"]


def test_a_shop_without_buys_buys_nothing():
    w = new_world()
    w.campaign.shops["tienda_de_borin"].buys.clear()
    c = with_char(w, "J1", location="tienda", gold=0)
    c.inventory.append("espada_corta")
    assert "aquí no compran" in texts(dm(w, "J1", "vender espada"))
    assert "compran:" not in texts(dm(w, "J1", "mirar")).lower()


def test_a_shop_that_only_buys_sells_nothing():
    w = new_world()
    _second_shop(w, sells=[])
    with_char(w, "J1", location="taberna", gold=50)
    assert "aquí no se vende nada" in texts(dm(w, "J1", "comprar pocion"))
    look = texts(dm(w, "J1", "mirar"))
    assert "En venta" not in look and "Aquí compran:\nPoción (pocion): 2o" in look


def test_selling_the_worn_copy_takes_it_off():
    """The one rule for losing what you have on (sold, traded, robbed): the
    last copy leaving takes it off — said in the reply."""
    w = new_world()
    c = with_char(w, "J1", location="tienda", gold=0, attack=3)
    c.inventory.append("espada_corta")
    dm(w, "J1", "equipar espada")
    out = texts(dm(w, "J1", "vender espada"))
    assert "ya no está en uso" in out and c.gold == 5
    assert c.equipped == {} and w.stat_of(c, "attack") == 3


def test_selling_a_spare_keeps_the_worn_one_on():
    w = new_world()
    c = with_char(w, "J1", location="tienda", gold=0)
    c.inventory += ["espada_corta", "espada_corta"]
    dm(w, "J1", "equipar espada")
    out = texts(dm(w, "J1", "vender espada"))
    assert "ya no está en uso" not in out
    assert c.equipped == {"arma": "espada_corta"} and c.inventory == ["espada_corta"]


def test_a_shop_in_an_adventure_room_trades_there():
    from helpers import enter_adventure
    w = new_world()
    _second_shop(w, location="cripta")
    c = with_char(w, "J1", location="plaza", gold=10)
    enter_adventure(w, "J1", at="cripta")
    assert c.location == "cripta"
    dm(w, "J1", "comprar pocion")
    assert "pocion" in c.inventory


def test_the_demo_shop_buys_back_the_sword():
    w = new_world()
    c = with_char(w, "J1", location="tienda", gold=10)
    dm(w, "J1", "comprar espada")
    look = texts(dm(w, "J1", "mirar"))
    assert "Aquí compran:\nEspada corta (espada_corta): 5o" in look
    dm(w, "J1", "vender espada")
    assert c.gold == 5 and w.shop_stock["tienda_de_borin"]["espada_corta"] == 1
