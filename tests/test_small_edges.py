"""Small paths no test walked (coverage + mutmut, 2026-09-24)."""

from engine import dispatch, stealth, story
from engine.dispatch import handle_message
from engine.model import Edge
from helpers import enter_adventure, new_world, with_char
from transport.base import Message
from transport.sim import SimTransport


def _dm(w, node, text):
    return handle_message(w, Message(node, "dm", None, "DM", text), 0.0)


def _texts(replies):
    return "\n".join(r.text for r in replies)


# --- story edges: the DSL on chapter transitions ----------------------------

def _crypt(w):
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    inst = w.running["cripta_del_goblin"]
    inst.chapter().paths[:] = []
    return inst


def test_a_chapter_edge_can_read_the_world():
    w = new_world()
    inst = _crypt(w)
    inst.chapter().paths.append(Edge(to="victoria", conditions=["world.alarma"]))
    story.advance_story(w)
    assert "cripta_del_goblin" in w.running             # not yet
    w.flags.add("alarma")
    story.advance_story(w)
    assert "cripta_del_goblin" not in w.running         # the terminal chapter ran


def test_a_chapter_edge_can_negate():
    w = new_world()
    inst = _crypt(w)
    inst.chapter().paths.append(Edge(to="victoria", conditions=["not.flag.goblin_vivo"]))
    inst.flags.add("goblin_vivo")
    story.advance_story(w)
    assert "cripta_del_goblin" in w.running
    inst.flags.discard("goblin_vivo")
    story.advance_story(w)
    assert "cripta_del_goblin" not in w.running


def test_an_unknown_edge_verb_never_fires():
    w = new_world()
    inst = _crypt(w)
    inst.chapter().paths.append(Edge(to="victoria", conditions=["rumor.x"]))
    story.advance_story(w)
    assert "cripta_del_goblin" in w.running


# --- creation ----------------------------------------------------------------

def test_a_living_character_cannot_be_replaced():
    w = new_world()
    with_char(w, "J1", name="Ana", location="plaza")
    assert "ya tienes un personaje: Ana" in _texts(_dm(w, "J1", "crear Otra"))


def test_creation_asks_again_on_a_bad_number():
    w = new_world(with_origins=True)
    _dm(w, "J1", "crear Ana")
    assert "Elige un número" in _texts(_dm(w, "J1", "9"))
    assert w.pending["J1"].stage == "choose_origin"


def test_no_birth_when_the_world_has_no_spawn():
    w = new_world()
    w.campaign.world.spawn, w.campaign.world.locations = "", []   # (the loader forbids it)
    assert "terminado" in _texts(_dm(w, "J1", "crear Ana"))
    assert "J1" not in w.pending


# --- dispatch, items, stealth, quests ------------------------------------------

def test_repetir_with_nothing_sent_yet():
    w = new_world()
    assert "nada que repetir" in _texts(_dm(w, "J1", "repetir"))


def test_pump_answers_what_the_transport_heard():
    w = new_world()
    t = SimTransport()
    t.inject(Message("J1", "dm", None, "DM", "ayuda"))
    dispatch.pump(w, t)
    assert any(m.to == "J1" for m in t.outbox)


def test_using_what_you_do_not_carry():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "no llevas «pocion»" in _texts(_dm(w, "J1", "usar pocion"))


def test_a_dead_creature_notices_nobody():
    w = new_world()
    w.bestiary["goblin"].perception = 200
    w.bestiary["goblin"].on_noticing = "attack"
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    w.running["cripta_del_goblin"].monsters["goblin"].hp = 0
    sneaker = w.characters["J1"]
    sneaker.location = "tunel"
    _dm(w, "J1", "colarse cripta")
    assert sneaker.location == "cripta" and sneaker.sneaking
    assert "visto_por.goblin" not in sneaker.flags


def test_a_quest_reward_can_be_an_item():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    quest = next(iter(w.quests.values()))
    quest.complete_give_items = ["pocion"]
    from engine import quests
    out = quests._complete(w, "J1", char, quest)
    assert "pocion" in char.inventory
    assert "Poción" in out[0].text


# --- second mutmut pass ----------------------------------------------------------

def test_buying_takes_exactly_the_price_and_one_from_stock():
    w = new_world()
    char = with_char(w, "J1", location="tienda", gold=10)       # the sword costs 10
    stock = w.shop_stock["espada_corta"]
    _dm(w, "J1", "comprar espada")
    assert char.gold == 0 and "espada_corta" in char.inventory
    assert w.shop_stock["espada_corta"] == stock - 1


def test_buying_the_last_one_leaves_none():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    with_char(w, "J2", location="tienda", gold=50)
    w.shop_stock["espada_corta"] = 1
    _dm(w, "J1", "comprar espada")
    assert "espada_corta" not in w.characters["J2"].inventory
    assert "Espada corta" in _texts(_dm(w, "J2", "comprar espada"))
    assert w.characters["J2"].gold == 50


def test_creation_choices_accumulate_across_steps():
    w = new_world(with_origins=True)
    graph = w.origins["clero"].graph
    first = graph.steps["voto"].options[0]
    second = graph.steps["milagro"].options[0]
    first.set_flags, first.give_items = ["juro"], ["pocion"]
    second.set_flags, second.give_items = ["rezo"], ["pocion"]
    _dm(w, "J1", "crear Ana")
    from engine.creation import _origin_order
    n = _origin_order(w).index("clero") + 1
    for answer in (str(n), "1", "1", "-"):
        _dm(w, "J1", answer)
    char = w.characters["J1"]
    assert {"juro", "rezo"} <= char.flags
    assert char.inventory.count("pocion") == 2
    assert len(char.backstory) == 2 and all(char.backstory)
    assert char.description == w.campaign.character_start.default_description   # «-»
