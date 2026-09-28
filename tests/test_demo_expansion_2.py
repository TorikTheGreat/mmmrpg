"""The demo expansion, second pass: multiplayer on the crypt and on El Faro.

Content only — no engine changes:
  - the goblin's parley (a card game): bet and catch him cheating (PCP vs
    PCP), a bribe, and a failed accusation that makes him strike first. His
    retreat opens the same victory his death opens (`goblin_se_fue`);
  - two rooms, one trick: Pascual, in the tunnel, lets whoever looks through
    the crack see the goblin's ace — that player can unmask him in the crypt
    without a roll;
  - El Faro as a group effort: two parts (the wood with Borin, the guard with
    Ulla), one per militia member; the solo 30-gold path still exists.
"""

import random

from engine.dispatch import handle_message
from helpers import new_world, pick, with_char
from engine.message import Message

CRIPTA = "cripta_del_goblin"


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _rolls(monkeypatch, value):
    """Force the dialogue stream's next d100."""
    monkeypatch.setattr(random.Random, "randint", lambda self, a, b: value)


def _party_in_the_crypt(w, doors=(("J1", "cripta"), ("J2", "tunel")), gold=20):
    for node, at in doors:
        with_char(w, node, name=node, location="plaza", gold=gold)
        w.characters[node].flags.add("vio_el_robo")
        w.admit(node, CRIPTA, at=at)
    return w.running[CRIPTA]


# --- the goblin's card game ------------------------------------------------------

def test_catching_the_goblin_cheating_wins_the_crypt_without_a_kill(monkeypatch):
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "cripta"), ("J2", "cripta")))
    _dm(w, "J1", "hablar goblin")
    assert w.pending["J1"].kind == "parley"
    pick(w, "J1", "Jugar una mano")
    assert w.characters["J1"].gold == 15                  # the bet is paid
    _rolls(monkeypatch, 1)
    out = pick(w, "J1", "Acusarlo de trampa")
    assert "(PCP: lo logras)" in _texts(out)
    assert CRIPTA not in w.running                        # the same victory...
    assert "cripta_limpiada" in w.flags                   # ...marks the world the same
    for node in ("J1", "J2"):
        assert "defeated.goblin" not in w.characters[node].flags   # nobody beat him
        assert w.characters[node].location == "plaza"
    assert "la cripta queda sin goblin" in _texts(out).lower()   # the victory news


def test_a_false_accusation_makes_the_goblin_strike_first(monkeypatch):
    w = new_world()
    inst = _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Jugar una mano")
    _rolls(monkeypatch, 100)
    out = pick(w, "J1", "Acusarlo de trampa")
    assert "(PCP: fallas)" in _texts(out)
    assert "cripta" in w.combats                          # the table goes over
    assert inst.current_chapter == "descenso"
    assert "goblin_se_fue" not in inst.flags


def test_paying_and_keeping_quiet_returns_to_the_table():
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Jugar una mano")
    pick(w, "J1", "Perder y callar")
    assert w.pending["J1"].step == "mesa"                 # another hand, another bet
    assert w.characters["J1"].gold == 15


def test_a_bribe_sends_the_goblin_away():
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Sobornarlo")
    assert w.characters["J1"].gold == 10
    assert "cripta_limpiada" in w.flags


def test_a_bribe_you_cannot_afford_leaves_the_goblin_at_the_table():
    w = new_world()
    inst = _party_in_the_crypt(w, doors=(("J1", "cripta"),), gold=4)
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Sobornarlo")
    assert w.characters["J1"].gold == 4
    assert inst.current_chapter == "descenso" and "goblin" in inst.monsters


def test_killing_the_goblin_still_wins_as_before():
    w = new_world()
    inst = _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    inst.flags.add("goblin_muerto")
    from engine import story
    story.advance_story(w)
    assert "cripta_limpiada" in w.flags and CRIPTA not in w.running


# --- two rooms, one trick ------------------------------------------------------------

def test_the_spy_in_the_tunnel_unmasks_the_goblin_in_public():
    """J2 looks through the crack in the tunnel, walks to the crypt and, in a
    public scene the whole table hears, shows everyone the ace: no roll."""
    w = new_world()
    _party_in_the_crypt(w)
    _ch(w, "J2", "tunel", "!hablar Pascual")
    pick(w, "J2", "Mirar por la grieta")
    assert "vio_la_trampa_del_goblin" in w.characters["J2"].flags

    # who did not look cannot point at the ace
    _dm(w, "J1", "hablar goblin")
    step = w.running[CRIPTA].adventure.parleys["goblin"].steps["mesa"]
    assert not any(step.options[i].text.startswith("Señalar") for i in w.pending["J1"].shown)
    _dm(w, "J1", "9")

    _dm(w, "J2", "ir cripta")
    _ch(w, "J2", "cripta", "!hablar goblin")
    out = pick(w, "J2", "Señalar el as")
    assert any(r.kind == "channel" and r.target == "cripta" and "as" in r.text for r in out)
    assert "cripta_limpiada" in w.flags
    assert w.characters["J1"].location == w.characters["J2"].location == "plaza"


def test_pascual_remembers_what_you_saw():
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "tunel"),))
    _dm(w, "J1", "hablar Pascual")
    pick(w, "J1", "Mirar por la grieta")
    _dm(w, "J1", "hablar Pascual")
    out = pick(w, "J1", "¿Qué hago con lo que vi?")
    assert "cripta" in _texts(out)
    step = w.npcs["cripta_pascual"].dialogue.steps["escondite"]
    assert not any(step.options[i].text.startswith("Mirar") for i in w.pending["J1"].shown)


def test_the_table_told_where_to_look_unmasks_the_goblin_without_a_roll(monkeypatch):
    """The spy's knowledge pays when SAID: a player who never looked through
    the crack checks the ear (as the spy told the table) and wins, no roll."""
    w = new_world()
    inst = _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Jugar una mano")
    pick(w, "J1", "Revisarle")
    step = inst.adventure.parleys["goblin"].steps["revisar"]
    assert [step.options[i].text for i in w.pending["J1"].shown] == [
        "Mirarle la manga", "Mirarle la oreja", "Mirarle el sombrero"]   # same for all
    _rolls(monkeypatch, 100)                              # no roll decides this
    out = pick(w, "J1", "Mirarle la oreja")
    assert "PCP" not in _texts(out)
    assert CRIPTA not in w.running and "cripta_limpiada" in w.flags
    assert "defeated.goblin" not in w.characters["J1"].flags


def test_a_wrong_guess_makes_the_goblin_strike_first():
    w = new_world()
    inst = _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Jugar una mano")
    pick(w, "J1", "Revisarle")
    pick(w, "J1", "Mirarle la manga")
    assert "cripta" in w.combats
    assert inst.current_chapter == "descenso" and "goblin_se_fue" not in inst.flags


def test_the_spy_can_point_at_the_ace_mid_hand():
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "cripta"),))
    w.characters["J1"].flags.add("vio_la_trampa_del_goblin")
    _dm(w, "J1", "hablar goblin")
    pick(w, "J1", "Jugar una mano")
    pick(w, "J1", "Señalar el as")
    assert "cripta_limpiada" in w.flags


def test_pascual_keeps_talking_after_the_look():
    w = new_world()
    _party_in_the_crypt(w, doors=(("J1", "tunel"),))
    _dm(w, "J1", "hablar Pascual")
    pick(w, "J1", "Mirar por la grieta")
    assert w.pending["J1"].step == "escondite"            # the talk goes on
    out = pick(w, "J1", "¿Qué hago con lo que vi?")
    assert "cripta" in _texts(out)
    pick(w, "J1", "Ir a la cripta")
    assert w.characters["J1"].location == "cripta" and "J1" not in w.pending


# --- El Faro, a group effort -------------------------------------------------------

def _militia(w, nodes=("J1", "J2"), gold=20):
    for node in nodes:
        with_char(w, node, name=node, location="tienda", gold=gold)
        w.characters[node].faction = "milicia"
    w.flags.add("hierro_recuperado")                    # the town owes them


def _take_the_venture(w, node):
    _dm(w, node, "hablar borin")
    pick(w, node, "Hablar de El Faro")
    pick(w, node, "Tomar la empresa")


def test_two_militia_members_found_el_faro_one_part_each():
    w = new_world()
    _militia(w)
    _take_the_venture(w, "J1")
    _dm(w, "J1", "hablar borin"); pick(w, "J1", "Hablar de El Faro")
    pick(w, "J1", "Poner la madera")
    assert "faro_madera" in w.flags and "el_faro" not in w.founded   # half a town

    # the same member cannot also stand the guard
    _dm(w, "J1", "hablar Ulla"); pick(w, "J1", "El Faro.")
    step = w.npcs["sargento"].dialogue.steps["obra"]
    assert not any(step.options[i].text.startswith("Hacer la guardia")
                   for i in w.pending["J1"].shown)
    _dm(w, "J1", "9")

    _take_the_venture(w, "J2")
    _dm(w, "J2", "hablar Ulla"); pick(w, "J2", "El Faro.")
    out = pick(w, "J2", "Hacer la guardia")
    assert "el_faro" in w.founded                         # the second part raised the town
    for node in ("J1", "J2"):
        assert w.characters[node].quests["la_fundacion_del_faro"].done
        assert node in w.secrets["el_faro"].holders
    assert w.characters["J1"].gold == 10 and w.characters["J2"].gold == 20
    assert any(r.kind == "channel" and r.target == "plaza" for r in out)


def test_the_parts_can_come_in_either_order():
    w = new_world()
    _militia(w)
    _take_the_venture(w, "J1")
    _dm(w, "J1", "hablar Ulla"); pick(w, "J1", "El Faro."); pick(w, "J1", "Hacer la guardia")
    _take_the_venture(w, "J2")
    _dm(w, "J2", "hablar borin"); pick(w, "J2", "Hablar de El Faro")
    step = w.npcs["borin"].dialogue.steps["faro"]
    assert any(step.options[i].text.startswith("Poner la madera")
               for i in w.pending["J2"].shown)             # J2 may still buy the wood
    pick(w, "J2", "Poner la madera")
    assert "el_faro" in w.founded


def test_one_part_alone_does_not_found_it():
    w = new_world()
    _militia(w, nodes=("J1",))
    _take_the_venture(w, "J1")
    _dm(w, "J1", "hablar borin"); pick(w, "J1", "Hablar de El Faro")
    pick(w, "J1", "Poner la madera")
    assert "el_faro" not in w.founded
    assert not w.characters["J1"].quests["la_fundacion_del_faro"].done


def test_outsiders_never_see_the_works():
    w = new_world()
    _militia(w, nodes=("J1",))
    with_char(w, "J3", name="J3", location="tienda")
    w.characters["J3"].faction = "cuervos"
    w.characters["J3"].flags.add("empresa_del_faro")      # even holding the flag
    _dm(w, "J3", "hablar Ulla")
    step = w.npcs["sargento"].dialogue.steps["guardia"]
    assert not any(step.options[i].text == "El Faro." for i in w.pending["J3"].shown)


def test_the_solo_purse_still_founds_it_alone():
    w = new_world()
    _militia(w, nodes=("J1",), gold=40)
    _take_the_venture(w, "J1")
    _dm(w, "J1", "hablar borin"); pick(w, "J1", "Hablar de El Faro")
    pick(w, "J1", "Aportar materiales")
    assert w.characters["J1"].gold == 10
    assert {"faro_madera", "faro_guardia"} <= w.flags
    assert "el_faro" in w.founded


def test_a_solo_who_gave_the_wood_can_pay_the_guard():
    w = new_world()
    _militia(w, nodes=("J1",), gold=40)
    _take_the_venture(w, "J1")
    _dm(w, "J1", "hablar borin"); pick(w, "J1", "Hablar de El Faro")
    pick(w, "J1", "Poner la madera")
    _dm(w, "J1", "hablar borin"); pick(w, "J1", "Hablar de El Faro")
    out = pick(w, "J1", "¿Qué falta?")
    assert "Falta la guardia" in _texts(out)                # the state, not a manual
    _dm(w, "J1", "9")
    _dm(w, "J1", "hablar Ulla"); pick(w, "J1", "El Faro.")
    pick(w, "J1", "Pagar la guardia")
    assert "el_faro" in w.founded and w.characters["J1"].gold == 10   # 10 + 20


def test_a_cleared_crypt_is_no_longer_a_rumour_to_chase():
    w = new_world()
    with_char(w, "J1", name="J1", location="taberna")
    w.flags.add("cripta_limpiada")
    _dm(w, "J1", "hablar tabernero")
    pick(w, "J1", "¿Qué se cuenta?")
    step = w.npcs["tabernero"].dialogue.steps["mentidero"]
    shown = [step.options[i].text for i in w.pending["J1"].shown]
    assert "Lo del ladrón de la ladera" not in shown and "De la ladera" in shown
