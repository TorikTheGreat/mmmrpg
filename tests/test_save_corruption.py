"""A corrupt save is refused naming what is wrong (coverage + mutmut, 2026-09-24).

One healthy snapshot — a fight inside an adventure, an NPC talk, a character
mid-creation — then one corruption at a time. Restoring is strict on purpose
(engine/errors.py): a broken reference fails loudly, never cleaned up in
silence.
"""

import copy

import pytest

from engine.dispatch import handle_message
from engine.errors import SaveError
from engine.saves import restore, snapshot
from helpers import content_of, enter_adventure, new_world, with_char
from engine.message import Message


@pytest.fixture(scope="module")
def healthy():
    w = new_world(with_origins=True)
    with_char(w, "J1", location="plaza", hit_chance=0, attack=1)
    enter_adventure(w, "J1")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"), 0)
    with_char(w, "J2", location="tienda")
    w.characters["J2"].inventory.append("espada_corta")
    handle_message(w, Message("J2", "dm", None, "DM", "hablar borin"), 0)
    handle_message(w, Message("J3", "dm", None, "DM", "crear Ana"), 0)
    return snapshot(w)


def _restore(data):
    from engine.loader import load_content
    from helpers import CAMPAIGN
    return restore(data, load_content(CAMPAIGN))


def test_the_healthy_snapshot_restores(healthy):
    w = _restore(copy.deepcopy(healthy))
    assert "cripta" in w.combats and "J2" in w.pending and "J3" in w.pending


def _j1(d): return d["characters"]["J1"]
def _j2(d): return d["characters"]["J2"]
def _talk(d): return d["pending"]["J2"]
def _birth(d): return d["pending"]["J3"]
def _inst(d): return d["running"]["cripta_del_goblin"]
def _fight(d): return d["combats"]["cripta"]


CORRUPTIONS = [
    ("sneaking not a bool", lambda d: _j1(d).update(sneaking="yes"), "sneaking"),
    ("noticed but not hidden", lambda d: _j1(d).update(noticed_by=["J2"]), "noticed_by"),
    ("unknown origin", lambda d: _j1(d).update(origin="marciano"), "origin"),
    ("adventure not running", lambda d: d["running"].clear() or d["combats"].clear(), "running"),
    ("not on the roster", lambda d: _inst(d)["roster"].clear(), "roster"),
    ("equipped not a table", lambda d: _j2(d).update(equipped=["x"]), "equipped"),
    ("worn in the wrong slot", lambda d: _j2(d).update(equipped={"casco": "espada_corta"}), "slot"),
    ("unknown quest", lambda d: _j1(d)["quests"].update(nada={"objective": "", "done": True}), "quest"),
    ("unknown pending kind", lambda d: _talk(d).update(kind="sueño"), "kind"),
    ("creation grants unknown quest", lambda d: _birth(d).update(quest_ids=["nada"]), "nada"),
    ("creation grants unknown channel", lambda d: _birth(d).update(channel_ids=["nada"]), "nada"),
    ("creation unknown stage", lambda d: _birth(d).update(stage="volar"), "stage"),
    ("creation flags a bare string", lambda d: _birth(d).update(flags="rep.x"), "must be a list"),
    ("creation items a bare string", lambda d: _birth(d).update(items="pocion"), "must be a list"),
    ("creation backstory a bare string",
     lambda d: _birth(d).update(backstory="Nació."), "must be a list"),
    ("creation step without step", lambda d: _birth(d).update(stage="step", origin=None), "step"),
    ("creation unknown origin", lambda d: _birth(d).update(stage="step", origin="marciano",
                                                           step="x"), "origin"),
    ("creation effect malformed", lambda d: _birth(d).update(effects=[{"gold": "mucho"}]), "effect"),
    ("unknown chapter", lambda d: _inst(d).update(current_chapter="nada"), "chapter"),
    ("roster entry not an object", lambda d: _inst(d)["roster"].update(J1="plaza"), "roster"),
    ("monster outside the adventure", lambda d: _inst(d)["monsters"]["goblin"].update(
        location="plaza"), "goblin"),
    ("home is not a world room", lambda d: _inst(d)["roster"]["J1"].update(home="cripta"), "home"),
    ("bad on_noticing", lambda d: _inst(d)["monsters"]["goblin"].update(on_noticing="bailar"),
     "on_noticing"),
    ("fight in a room of no chapter", lambda d: _fight(d).update(location="plaza") or
     d["combats"].update(plaza=d["combats"].pop("cripta")), "not active"),
    ("empty turn order", lambda d: _fight(d).update(order=[], current=0), "order"),
    ("turn index out of range", lambda d: _fight(d).update(current=9), "turn"),
    ("unknown combatant", lambda d: _fight(d)["order"].append("fantasma"), "fantasma"),
    ("founded twice", lambda d: d.update(founded=["faro", "faro"]), "founded"),
    ("stock of an unknown item", lambda d: d["shop_stock"].update(nada=1), "nada"),
    ("missing field", lambda d: _j1(d).pop("hp"), "hp"),
]


@pytest.mark.parametrize("what, corrupt, match", CORRUPTIONS, ids=[c[0] for c in CORRUPTIONS])
def test_a_corrupt_save_is_refused(healthy, what, corrupt, match):
    data = copy.deepcopy(healthy)
    corrupt(data)
    with pytest.raises(SaveError, match=match):
        _restore(data)


STALE_TALKS = [
    ("unknown mode", lambda d: _talk(d).update(mode="grito"), "mode"),
    ("unknown step", lambda d: _talk(d).update(step="nada"), "step"),
    ("prologue that is gone", lambda d: _talk(d).update(kind="prologue", source="nada"), "nada"),
]


@pytest.mark.parametrize("what, corrupt, match", STALE_TALKS, ids=[c[0] for c in STALE_TALKS])
def test_a_stale_conversation_is_closed_and_the_rest_loads(healthy, what, corrupt, match):
    """Marco, 2026-09-25: a conversation half-way is the one thing a restore
    lets go — everything with value stays strict (the table above)."""
    data = copy.deepcopy(healthy)
    corrupt(data)
    w = _restore(data)
    assert "J2" not in w.pending and "J2" in w.characters
    assert "J3" in w.pending                        # the creation is untouched
    assert any(match in note for note in w.restore_notes)


def test_a_save_wearing_what_it_does_not_carry_is_refused():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.equipped = {"arma": "espada_corta"}           # not in the inventory
    with pytest.raises(SaveError, match="does not carry"):
        restore(snapshot(w), content_of(w))
