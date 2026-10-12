"""`take_items` on dialogue options — the barter (Marco, 2026-09-30: a tree
that trades water for coconuts). Like a gold cost: all of it, copies
counted, or the option fails whole — no flags, no ending, no door — says
what is missing, and can be tried again."""

from mmmrpg.engine.model import (
    Interaction, InteractionOption, InteractionStep, Item, Npc, NpcPlacement,
)
from mmmrpg.engine.state import PendingDialogue
from helpers import dm, new_world, texts, with_char


def _islander(w, *options):
    """An NPC on the plaza whose one step offers `options`; agua and coco
    registered as items."""
    for iid, name in (("agua", "Agua"), ("coco", "Coco")):
        w.campaign.items[iid] = Item(id=iid, name=name)
    w.npcs["isleno"] = Npc(id="isleno", name="Isleño", dialogue=Interaction(
        start="playa", steps={"playa": InteractionStep(
            id="playa", prompt="«¿Traes agua?»", options=list(options))}))
    w.campaign.npcs.append(NpcPlacement(npc="isleno", location="plaza"))


TRADE = InteractionOption(text="Dos aguas por un coco.", lore="Hecho.",
                          take_items=["agua", "agua"], give_items=["coco"],
                          set_flags=["comercio"])


def test_a_trade_takes_everything_and_gives_its_part():
    w = new_world()
    _islander(w, TRADE)
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["agua", "agua", "pocion"]
    dm(w, "J1", "hablar isleno")
    out = texts(dm(w, "J1", "1"))
    assert "Hecho.  Entregas: Agua (agua) x2.  Recibes: Coco (coco)." in out
    assert char.inventory == ["pocion", "coco"] and "comercio" in char.flags


def test_short_of_one_copy_nothing_happens_and_the_talk_waits():
    w = new_world()
    _islander(w, TRADE)
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("agua")
    dm(w, "J1", "hablar isleno")
    out = texts(dm(w, "J1", "1"))
    assert out == "Te falta: Agua (agua). Inténtalo cuando lo tengas todo."
    assert char.inventory == ["agua"] and "comercio" not in char.flags
    assert isinstance(w.pending.get("J1"), PendingDialogue)          # still on the step
    char.inventory.append("agua")                                    # ...fetch the second
    dm(w, "J1", "1")
    assert char.inventory == ["coco"] and "comercio" in char.flags


def test_the_message_names_every_missing_copy():
    w = new_world()
    _islander(w, TRADE)
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar isleno")
    assert "Te faltan: Agua (agua) x2." in texts(dm(w, "J1", "1"))


def test_a_trade_that_falls_short_opens_no_door():
    """Nothing applies — not even the flags a placing ending raises before
    its door check."""
    w = new_world()
    _islander(w, InteractionOption(text="Pagar el pasaje.", take_items=["agua"],
                                   set_flags=["vio_el_robo"], enter="cripta_del_goblin"))
    char = with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar isleno")
    dm(w, "J1", "1")
    assert not char.adventure and "vio_el_robo" not in char.flags
    char.inventory.append("agua")
    dm(w, "J1", "1")
    assert char.adventure == "cripta_del_goblin" and char.inventory == []


def test_trading_away_what_you_wear_takes_it_off():
    w = new_world()
    _islander(w, InteractionOption(text="Mi espada por un coco.",
                                   take_items=["espada_corta"], give_items=["coco"]))
    char = with_char(w, "J1", location="plaza", attack=3)
    char.inventory.append("espada_corta")
    dm(w, "J1", "equipar espada")
    dm(w, "J1", "hablar isleno")
    dm(w, "J1", "1")
    assert char.equipped == {} and w.stat_of(char, "attack") == 3
    assert char.inventory == ["coco"]


def test_one_missing_copy_reads_singular_several_plural():
    w = new_world()
    _islander(w, TRADE)
    char = with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar isleno")
    assert texts(dm(w, "J1", "1")).startswith("Te faltan: Agua (agua) x2.")
    char.inventory.append("agua")
    assert texts(dm(w, "J1", "1")).startswith("Te falta: Agua (agua).")


def test_trading_away_what_you_wear_says_it_is_off():
    w = new_world()
    _islander(w, InteractionOption(text="Mi espada por un coco.",
                                   take_items=["espada_corta"], give_items=["coco"]))
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("espada_corta")
    dm(w, "J1", "equipar espada")
    dm(w, "J1", "hablar isleno")
    assert "Ya no usas: Espada corta (espada_corta)." in texts(dm(w, "J1", "1"))


def test_handing_over_and_getting_back_what_you_wear_keeps_it_on():
    """A smith takes the sword and gives it back sharpened: still worn."""
    w = new_world()
    _islander(w, InteractionOption(text="Afilar la espada.", lore="Afilada.",
                                   take_items=["espada_corta"], give_items=["espada_corta"]))
    char = with_char(w, "J1", location="plaza", attack=3)
    char.inventory.append("espada_corta")
    dm(w, "J1", "equipar espada")
    dm(w, "J1", "hablar isleno")
    out = texts(dm(w, "J1", "1"))
    assert char.equipped == {"arma": "espada_corta"} and w.stat_of(char, "attack") == 7
    assert "Ya no usas" not in out


def test_a_placing_ending_pays_once_the_door_has_opened():
    """The key the door reads is handed over only after you are through
    (review 2026-09-30: taking it first shut the door it opened)."""
    w = new_world()
    w.campaign.items["llave"] = Item(id="llave", name="Llave")
    w.adventures["cripta_del_goblin"].entry = ["has.llave"]
    _islander(w, InteractionOption(text="Dar la llave y entrar.", lore="Pasa.",
                                   take_items=["llave"], give_items=["agua"],
                                   set_flags=["pago"], enter="cripta_del_goblin"))
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("llave")
    dm(w, "J1", "hablar isleno")
    out = texts(dm(w, "J1", "1"))
    assert char.adventure == "cripta_del_goblin"
    assert char.inventory == ["agua"] and "pago" in char.flags
    assert out.index("Entregas: Llave (llave)") < out.index("Recibes: Agua (agua)")
    assert out.index("Pasa.") < out.index(w.running["cripta_del_goblin"].chapter().title)
