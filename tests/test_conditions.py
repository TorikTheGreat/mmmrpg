"""The condition grammar, read the same way by the game, the chapter edges
and the loader's checks (mmmrpg/engine/conditions.py)."""

from mmmrpg.engine import conditions
from helpers import new_world, with_char


def test_negation_is_looked_through_any_number_of_times():
    assert conditions.split("flag.x") == (False, "flag", "x")
    assert conditions.split("not.flag.x") == (True, "flag", "x")
    assert conditions.split("not.not.world.a.b") == (False, "world", "a.b")


def test_a_milestone_threshold_is_category_and_count():
    assert conditions.milestone_threshold("combate.bestias.3") == ("combate.bestias", 3)
    for bad in ("combate", "3", "combate.tres", "combate.²"):
        assert conditions.milestone_threshold(bad) is None, bad


def test_a_double_negation_reads_the_same_everywhere():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("x")
    assert w.condition_met(char, "not.not.flag.x")


def test_not_negates_any_condition():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    assert w.condition_met(char, "not.flag.acepte_el_encargo")
    char.flags.add("acepte_el_encargo")
    assert not w.condition_met(char, "not.flag.acepte_el_encargo")
    assert w.condition_met(char, "not.not.flag.acepte_el_encargo")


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
