"""Chapter transitions inside a running adventure.

The world has no graph, so everything here is scoped to an instance: only its
members move, and the only condition the engine understands is `flag.<name>`.
Whatever the engine knows mechanically (a creature died, everyone is down) is
reported as the flag the *content* named — which is what lets an adventure end
in something other than a battle.
"""

from engine import story
from engine.dispatch import handle_message
from helpers import enter_adventure, new_world, with_char
from engine.message import Message
from engine.model import Edge


def _in_crypt(node="J1", *, home="plaza", hit_chance=100, attack=5):
    w = new_world()
    with_char(w, node, location=home, hit_chance=hit_chance, attack=attack)
    return w, enter_adventure(w, node)


def _attack(w, node="J1"):
    return handle_message(w, Message(node, "channel", "cripta", None, "!atacar goblin"))


# --- conditions --------------------------------------------------------

def test_no_flag_no_transition():
    w, inst = _in_crypt()
    assert story.advance_story(w) == []
    assert inst.current_chapter == "descenso"


def test_flag_fires_the_transition():
    w, inst = _in_crypt()
    inst.flags.add("goblin_muerto")
    story.advance_story(w)
    assert not w.running                      # victoria is terminal: the adventure ended


def test_unknown_condition_never_fires():
    w, inst = _in_crypt()
    inst.adventure.chapters["descenso"].paths[0].conditions = ["quien_sabe.que"]
    inst.flags.add("goblin_muerto")
    assert story.advance_story(w) == []
    assert inst.current_chapter == "descenso"


# --- engine events become the flags the content named ------------------

def test_a_creatures_death_raises_the_declared_flag_and_ends_it():
    w, inst = _in_crypt()
    _attack(w)                                # 10 -> 5
    _attack(w)                                # 5 -> 0: dies
    assert "goblin_muerto" in inst.flags      # on_death, exactly as the encounter declared
    assert not w.running


def test_everyone_down_raises_on_all_down():
    w, inst = _in_crypt()
    w.characters["J1"].hp = 0
    story.advance_story(w)
    assert "grupo_caido" in inst.flags        # on_all_down, as the adventure declared


# --- endings stage their own epilogue ----------------------------------

def test_victory_returns_members_where_that_ending_says():
    w, inst = _in_crypt(home="tienda")        # entered from the shop...
    inst.flags.add("goblin_muerto")
    story.advance_story(w)
    assert w.characters["J1"].location == "plaza"   # ...but victory stages you in the plaza
    assert w.characters["J1"].adventure == ""


def test_defeat_returns_members_to_its_own_room():
    w, inst = _in_crypt()
    inst.flags.add("grupo_caido")
    story.advance_story(w)
    assert w.characters["J1"].location == "taberna"


def test_ending_frees_the_instance_and_its_channels():
    w, inst = _in_crypt()
    inst.flags.add("goblin_muerto")
    story.advance_story(w)
    assert w.running == {}                    # the adventure slots are free for the next one


# --- an adventure moves only its own members ---------------------------

def test_a_transition_never_touches_players_in_the_world():
    w, inst = _in_crypt()
    bystander = with_char(w, "J2", name="Borin", location="taberna")
    inst.flags.add("goblin_muerto")
    story.advance_story(w)
    assert bystander.location == "taberna"    # never in the roster, never moved
    assert bystander.adventure == ""


# --- chapter edges read the condition grammar ---------------------------------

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
