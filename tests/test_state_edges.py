"""World-state and abandon paths no test walked (coverage + mutmut, 2026-09-24)."""

from engine.dispatch import handle_message
from engine.state import CombatState
from helpers import enter_adventure, new_world, with_char
from engine.message import Message


def _dm(w, node, text):
    return handle_message(w, Message(node, "dm", None, "DM", text), 0.0)


def _texts(replies):
    return "\n".join(r.text for r in replies)


# --- conditions and doors -------------------------------------------------

def test_personal_conditions_are_false_without_a_character():
    w = new_world()
    w.flags.add("x")
    assert w.condition_met(None, "world.x")
    assert not w.condition_met(None, "flag.x")


def test_an_unknown_condition_verb_is_false():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    assert not w.condition_met(char, "rumor.x")
    assert w.condition_met(char, "not.rumor.x")


def test_an_adventure_without_a_hook_admits_nobody():
    w = new_world()
    with_char(w, "J1", location="plaza")
    w.adventures["cripta_del_goblin"].entry = []
    assert not w.may_enter("J1", "cripta_del_goblin")


def test_no_free_slot_no_admission():
    w = new_world()
    with_char(w, "J1", location="plaza")
    with_char(w, "J2", location="plaza")
    enter_adventure(w, "J1")
    w.characters["J2"].flags.add("acepte_el_encargo")
    assert w.admit("J2", "la_bodega_del_cuervo") is None
    assert w.characters["J2"].adventure == ""


# --- leaving ----------------------------------------------------------------

def test_leaving_keeps_the_adventure_for_those_who_stay():
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, location="plaza")
        enter_adventure(w, n)
    home = w.leave_adventure("J1")
    assert home == "plaza" and w.characters["J1"].location == "plaza"
    assert "cripta_del_goblin" in w.running


def test_a_room_resolves_wherever_it_lives():
    w = new_world()
    assert w.location("plaza").id == "plaza"
    assert w.location("cripta") is None                  # not running: not a place
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    assert w.location("cripta").id == "cripta"
    assert w.location("no_existe") is None


def test_a_death_that_empties_a_fight_order_is_harmless():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    w.combats["cripta"] = CombatState(location="cripta", order=["J1"],
                                      adventure="cripta_del_goblin")
    w.characters["J1"].hp = 0
    handle_message(w, Message("J1", "dm", None, "DM", "crear Otra"))
    fight = w.combats.get("cripta")
    assert fight is None or "J1" not in fight.order


# --- abandon ----------------------------------------------------------------

def test_abandoning_nothing_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "ninguna aventura" in _texts(_dm(w, "J1", "abandonar"))


def test_abandoning_an_unknown_thing_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "ninguna misión ni aventura llamada «dragón»" in _texts(_dm(w, "J1", "abandonar dragón"))


def test_the_adventure_can_be_abandoned_by_its_name():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    out = _dm(w, "J1", "abandonar cripta")
    assert w.characters["J1"].adventure == ""
    assert "abandoned.cripta_del_goblin" in w.characters["J1"].flags
    assert any("Abandonas" in r.text for r in out)
