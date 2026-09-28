"""The condition grammar, read the same way by the game, the chapter edges
and the loader's checks (engine/conditions.py)."""

from engine import conditions


def test_negation_is_looked_through_any_number_of_times():
    assert conditions.split("flag.x") == (False, "flag", "x")
    assert conditions.split("not.flag.x") == (True, "flag", "x")
    assert conditions.split("not.not.world.a.b") == (False, "world", "a.b")


def test_a_milestone_threshold_is_category_and_count():
    assert conditions.milestone_threshold("combate.bestias.3") == ("combate.bestias", 3)
    for bad in ("combate", "3", "combate.tres", "combate.²"):
        assert conditions.milestone_threshold(bad) is None, bad


def test_a_double_negation_reads_the_same_everywhere():
    from helpers import new_world, with_char
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("x")
    assert w.condition_met(char, "not.not.flag.x")
