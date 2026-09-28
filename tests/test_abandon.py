"""`abandonar`: leaving an adventure (or a quest) is always allowed, except
mid-fight or caged; it takes you home, marks you, and costs whatever
the content says (`on_abandon`)."""

from mmmrpg.engine.model import InteractionOption
from mmmrpg.engine.state import PendingDialogue
from helpers import ch, dm, enter_adventure, new_world, party_in_bodega, texts, with_char


def test_abandoning_an_adventure_returns_you_home_and_marks_you():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    replies = dm(w, "J1", "abandonar")
    assert char.adventure == "" and char.location == "plaza"
    assert "abandoned.cripta_del_goblin" in char.flags
    assert "cripta_del_goblin" not in w.running    # the last one out closes it
    assert any(r.kind == "channel" and r.target == "plaza" for r in replies)


def test_the_adventure_can_be_abandoned_by_its_name():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    out = dm(w, "J1", "abandonar cripta")
    assert w.characters["J1"].adventure == ""
    assert "abandoned.cripta_del_goblin" in w.characters["J1"].flags
    assert any("Abandonas" in r.text for r in out)


def test_abandoning_nothing_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "ninguna aventura" in texts(dm(w, "J1", "abandonar"))


def test_abandoning_an_unknown_thing_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    out = texts(dm(w, "J1", "abandonar dragón"))
    assert "ninguna misión ni aventura llamada «dragón»" in out


def test_the_designer_decides_what_abandoning_costs():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    w.adventures["cripta_del_goblin"].on_abandon = InteractionOption(
        text="", lore="El pueblo te ve volver con las manos vacías.",
        set_flags=["rep.cobarde"], announce="Alguien huye de la cripta.")
    enter_adventure(w, "J1")
    replies = dm(w, "J1", "abandonar")
    assert "rep.cobarde" in char.flags
    assert "manos vacías" in texts(replies)
    assert any(r.target == "cripta" and "huye" in r.text for r in replies)


def test_an_abandon_block_rolls_its_own_effects():
    w = new_world()
    party_in_bodega(w, nodes=("J1",))
    char = w.characters["J1"]
    char.gold = 10
    w.adventures["la_bodega_del_cuervo"].on_abandon = InteractionOption(
        text="", effects={"gold": "-3"})
    dm(w, "J1", "abandonar")
    assert char.gold == 7


def test_no_abandoning_mid_fight():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    ch(w, "J1", "cripta", "!atacar goblin")
    assert "combate" in texts(dm(w, "J1", "abandonar"))
    assert char.adventure == "cripta_del_goblin"


def test_a_caged_player_cannot_abandon_the_adventure():
    w = new_world()
    party_in_bodega(w, nodes=("J1",))
    w.characters["J1"].flags.add("trapped.red")
    dm(w, "J1", "abandonar")
    assert w.characters["J1"].adventure == "la_bodega_del_cuervo"


def test_abandoning_ends_any_open_conversation():
    w = new_world()
    party_in_bodega(w, nodes=("J1",))
    w.pending["J1"] = PendingDialogue(kind="npc", source="prisionero", step="atado",
                                      shown=[0, 1], location="guarida")
    interaction_abandon = __import__("mmmrpg.engine.abandon", fromlist=["abandon"]).abandon
    interaction_abandon(w, "J1", w.characters["J1"], "")
    assert "J1" not in w.pending


def test_an_abandoned_quest_does_not_restart_by_itself():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("defeated.goblin")                 # fama_de_cazador's start_when
    dm(w, "J1", "estado")                          # any command runs the sweep
    assert "fama_de_cazador" in char.quests
    dm(w, "J1", "abandonar fama de cazador")
    assert "fama_de_cazador" not in char.quests
    dm(w, "J1", "estado")
    assert "fama_de_cazador" not in char.quests     # they said no
