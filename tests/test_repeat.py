"""Asking again over a lossy radio: `!!` repeats your last command in the
same medium; `repetir` resends the last DM burst exactly as it went out."""

from mmmrpg.engine.state import PendingCreation
from helpers import ch, dm, enter_adventure, new_world, texts, with_char


# --- !!: the last command again ------------------------------------------

def test_bang_bang_repeats_the_last_command_same_medium():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    ch(w, "J1", "cripta", "!atacar goblin")
    hp = w.running["cripta_del_goblin"].monsters["goblin"].hp
    w.combats["cripta"].current = w.combats["cripta"].order.index("J1")
    ch(w, "J1", "cripta", "!!")
    assert w.running["cripta_del_goblin"].monsters["goblin"].hp < hp


def test_bang_bang_with_no_history_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "nada que repetir" in texts(dm(w, "J1", "!!")).lower()


def test_bang_bang_from_a_stranger_on_a_channel_is_silent():
    """Code review 2026-09-24: no character, no public answer (airtime amplification)."""
    w = new_world()
    assert ch(w, "X9", "plaza", "!!") == []


def test_bang_bang_is_never_an_answer_to_creation():
    w = new_world()
    dm(w, "J1", "crear Ana")
    step = w.pending["J1"]
    stage = getattr(step, "stage", None)
    out = dm(w, "J1", "!!")
    assert "nada que repetir" in texts(out)
    assert getattr(w.pending["J1"], "stage", None) == stage


# --- repetir: the last burst, verbatim -------------------------------------

def test_repetir_resends_the_last_dm_burst_verbatim():
    w = new_world()
    with_char(w, "J1", location="plaza")
    w.last_burst["J1"] = ["[1/2] primera", "[2/2] segunda"]
    replies = dm(w, "J1", "repetir")
    assert [r.text for r in replies] == ["[1/2] primera", "[2/2] segunda"]
    assert all(r.packed for r in replies)          # delivery won't re-number them


def test_repetir_works_mid_conversation_without_ending_it():
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    w.last_burst["J1"] = ["lo último"]
    dm(w, "J1", "repetir")
    assert "J1" in w.pending


def test_repetir_with_nothing_sent_yet():
    w = new_world()
    assert "nada que repetir" in texts(dm(w, "J1", "repetir"))


def test_repetir_is_prose_while_describing_yourself():
    w = new_world(with_origins=True)
    dm(w, "J1", "crear Ana")
    for _ in range(20):
        p = w.pending.get("J1")
        if not isinstance(p, PendingCreation) or p.stage == "describe":
            break
        dm(w, "J1", "1")
    assert w.pending["J1"].stage == "describe"
    dm(w, "J1", "repetir")
    assert w.characters["J1"].description == "repetir"
