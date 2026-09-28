"""The demo expansion built to test MULTIPLAYER (night of 2026-09-25).

Content only — no engine changes: the mill adventure's two-room coordination,
the split-the-group decision, the vigía's parley; the town's bread quest that
needs two players; the Milicia/Cuervos truce and how it changes the patrol.
These are regression tests for the content: they walk the paths a party walks.
"""

from engine.dispatch import handle_message
from helpers import new_world, pick, with_char
from engine.message import Message

MOLINO = "el_molino_quemado"


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _party_at_the_mill(w, nodes=("J1", "J2"), gold=40, **stats):
    for n in nodes:
        with_char(w, n, name=n, location="plaza", gold=gold, **stats)
        w.admit(n, MOLINO, force=True, at="acequia")
    return w.running[MOLINO]


# --- the hook ------------------------------------------------------------------

def test_aurelia_sends_a_gathered_group_into_the_mill():
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, name=n, location="plaza")
    _dm(w, "J1", "hablar Aurelia"); pick(w, "J1", "¿Y el molino?"); pick(w, "J1", "Reunir un grupo")
    assert "oyo_el_molino" in w.characters["J1"].flags and w.characters["J1"].adventure == ""
    _dm(w, "J2", "hablar Aurelia"); pick(w, "J2", "¿Y el molino?"); pick(w, "J2", "Ir ya al molino")
    assert w.pending["J2"].kind == "prologue"
    pick(w, "J2", "Bajar por la acequia")
    assert w.characters["J2"].adventure == MOLINO


# --- the coordination puzzle -----------------------------------------------------

def test_two_players_in_two_rooms_open_the_way_together():
    w = new_world()
    inst = _party_at_the_mill(w)
    w.characters["J2"].location = "molienda"
    _dm(w, "J1", "hablar Ruperta"); pick(w, "J1", "Girar la manivela")
    assert inst.current_chapter == "la_muela"           # half is not enough
    _dm(w, "J2", "hablar Nando"); pick(w, "J2", "Tirar de la palanca")
    assert inst.current_chapter == "el_sotano"


def test_a_lone_player_can_still_do_both_halves():
    w = new_world()
    inst = _party_at_the_mill(w, nodes=("J1",))
    _dm(w, "J1", "hablar Ruperta"); pick(w, "J1", "Girar la manivela")
    _dm(w, "J1", "ir molienda")
    _dm(w, "J1", "hablar Nando"); pick(w, "J1", "Tirar de la palanca")
    assert inst.current_chapter == "el_sotano"


# --- the decision that splits the group ---------------------------------------------

def _to_the_cellar(w, inst):
    inst.flags.update({"compuerta_abierta", "freno_suelto"})
    from engine import story
    story.advance_story(w)
    assert inst.current_chapter == "el_sotano"
    for n in ("J1", "J2"):
        w.characters[n].location = "granero"


def test_jacintas_chest_is_each_players_own_choice_and_can_split_them():
    w = new_world()
    inst = _party_at_the_mill(w)
    _to_the_cellar(w, inst)
    _ch(w, "J1", "granero", "!hablar Jacinta")
    pick(w, "J1", "¿Qué hay en ese cofre?")             # the public decision opens
    assert w.pending["J1"].mode == w.pending["J2"].mode == "decision"
    gold = w.characters["J1"].gold
    pick(w, "J1", "Guardarte tu parte")
    pick(w, "J2", "No hay tiempo")
    assert w.characters["J1"].gold > gold and "rep.bolsillo_tiznado" in w.characters["J1"].flags
    assert w.characters["J2"].location == "escalera"      # the dissenter walked off
    assert w.characters["J1"].location == "granero"


# --- the vigía's parley ----------------------------------------------------------------

def test_a_bribe_gets_the_group_past_the_vigia():
    w = new_world()
    inst = _party_at_the_mill(w)
    _to_the_cellar(w, inst)
    w.characters["J1"].location = "escalera"
    _dm(w, "J1", "hablar vigia"); pick(w, "J1", "Ofrecerle 8 monedas")
    assert inst.current_chapter == "el_horno"
    assert "defeated.vigia" not in w.characters["J1"].flags


# --- the ending the world remembers ----------------------------------------------------

def test_freeing_the_mill_marks_the_world_and_aurelia_pays_the_crew():
    w = new_world()
    inst = _party_at_the_mill(w)
    w.characters["J1"].flags.add("oyo_el_molino")
    inst.flags.add("tizon_caido")
    from engine import story
    inst.current_chapter = "el_horno"
    story.advance_story(w)
    assert "molino_liberado" in w.flags and MOLINO not in w.running
    char = w.characters["J1"]
    assert char.location == "plaza"                      # the victory's return_to
    gold = char.gold
    _dm(w, "J1", "hablar Aurelia"); pick(w, "J1", "Vuelvo del molino")
    assert char.gold > gold
    _dm(w, "J1", "9")
    menu = next(r for r in _dm(w, "J1", "hablar Aurelia") if r.block).text
    assert "Vuelvo del molino" not in menu                # paid once
    assert "Ir al molino" not in menu                     # the main adventure plays once


# --- the bread: one part per player -------------------------------------------------------

def test_the_bread_needs_two_players():
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, name=n, location="plaza", gold=20)
    for n in ("J1", "J2"):
        _dm(w, n, "hablar Aurelia"); pick(w, n, "¿Y el pan?"); pick(w, n, "Me apunto")
    pick(w, "J1", "Poner la colecta")
    _dm(w, "J1", "9")
    _dm(w, "J1", "ir taberna"); _dm(w, "J1", "hablar Fermin")
    assert not any(line.split(") ", 1)[-1].startswith("Pagar el carro")
                   for r in _dm(w, "J1", "hablar Fermin") if r.block for line in r.text.splitlines())
    _dm(w, "J1", "9")
    _dm(w, "J2", "9")
    _dm(w, "J2", "ir taberna"); _dm(w, "J2", "hablar Fermin"); pick(w, "J2", "Pagar el carro")
    for n in ("J1", "J2"):
        assert w.characters[n].quests["el_pan_del_invierno"].done
    assert "pan_del_invierno" in w.flags


# --- the truce changes the patrol ---------------------------------------------------------

def _patrol_chance(w, char):
    raid = w.campaign.raids[0]
    stance = next((r for r in raid.stances
                   if all(w.condition_met(char, c) for c in r.when)), None) \
        or raid.factions.get(char.faction)
    return raid.chance + (stance.chance_mod if stance else 0)


def test_the_truce_changes_how_the_patrol_treats_the_milicia():
    w = new_world()
    guard = with_char(w, "M", name="Guardia", location="plaza")
    guard.faction = "milicia"
    base = _patrol_chance(w, guard)
    w.flags.add("tregua_sellada")
    assert _patrol_chance(w, guard) < base
    w.flags.discard("tregua_sellada"); w.flags.add("tregua_rota")
    assert _patrol_chance(w, guard) > base
    broken = _patrol_chance(w, guard)
    guard.flags.add("rep.rompio_la_tregua")              # the one who ambushed them
    assert _patrol_chance(w, guard) > broken
    crow = with_char(w, "C", name="Cuervo", location="plaza")
    crow.faction = "cuervos"
    crow.flags.add("rep.rompio_la_tregua")               # sold the route: helped the band
    assert _patrol_chance(w, crow) <= 0
