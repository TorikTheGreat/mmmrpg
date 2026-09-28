"""How a conversation stays open and how it ends: «9) Terminar» on every
list, «[fin]» on every ending, the NPC's farewell, looking at your sheet
mid-talk, talking again to whom you are talking to, and the questions
that return to the menu (T-Deck playtests, 2026-09-24/25)."""

import pytest

from helpers import dm, new_world, pick, texts, with_char


# --- looking without walking away -----------------------------------------

def test_checking_your_sheet_keeps_the_conversation_open():
    """Playtest 2026-09-24, Marco: before accepting a quest you must be able
    to check if you're ready. `estado` closed the talk with Mira."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    for command in ("estado", "inventario", "misiones", "ayuda", "canales"):
        replies = dm(w, "J1", command)
        assert "J1" in w.pending, command
        assert "Sigues hablando con Mira" in texts(replies), command
        assert any(r.block and "1)" in r.text for r in replies), command
    dm(w, "J1", "1")                              # and the answer still lands
    assert "primeros_pasos" in w.characters["J1"].quests


def test_acting_still_ends_the_conversation():
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar pregonera")
    dm(w, "J1", "ir tienda")
    assert "J1" not in w.pending


# --- «9) Terminar» and [fin] -----------------------------------------------

def test_every_conversation_offers_a_way_out_last():
    w = new_world()
    with_char(w, "J1", location="plaza")
    block = next(r for r in dm(w, "J1", "hablar mira") if r.block)
    assert block.text.splitlines()[-1] == "9) Terminar"


def test_nine_ends_the_conversation_with_fin():
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar mira")
    out = dm(w, "J1", "9")
    assert "J1" not in w.pending
    assert out[-1].text.endswith("[fin]")


def test_every_ending_says_fin():
    """Playtest 2026-09-25: buying Roque's round ends the talk — and says so."""
    w = new_world()
    with_char(w, "J1", location="taberna", gold=10)
    dm(w, "J1", "hablar roque")
    out = pick(w, "J1", "Invitar una ronda")
    assert "J1" not in w.pending and out[-1].text == "[fin]"


def test_leaving_says_the_npcs_farewell():
    """«Solo miraba.» options are gone (9 does it); their flavour lives on
    as the NPC's `farewell` (Marco, 2026-09-25)."""
    w = new_world()
    with_char(w, "J1", location="taberna")
    dm(w, "J1", "hablar roque")
    out = dm(w, "J1", "9")
    assert out[-1].text == "Roque vuelve a sus jarras. [fin]"
    assert "Solo miraba" not in texts(dm(w, "J1", "hablar roque"))


def test_an_informative_question_returns_to_the_menu():
    """Playtest 2026-09-25: answering «¿Alguna novedad?» to Mira ended the talk."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar mira")
    out = dm(w, "J1", "2")
    assert w.pending["J1"].step == "saludo"
    assert not any("[fin]" in r.text for r in out)


def test_a_step_is_capped_at_eight_options():
    from mmmrpg.engine.loader.interactions import _validate_interaction
    from mmmrpg.engine.errors import ContentError
    from mmmrpg.engine.model import Interaction, InteractionOption, InteractionStep
    graph = Interaction(start="a", steps={"a": InteractionStep(
        id="a", prompt="?", options=[InteractionOption(text=str(i)) for i in range(9)])})
    with pytest.raises(ContentError, match="at most 8"):
        _validate_interaction(graph, "npc x")


# --- talking again ----------------------------------------------------------

def test_an_interrupted_tutorial_can_be_resumed():
    """Playtest 2026-09-25: walking away from Mira mid-tutorial left no way
    back to the lesson."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar mira")
    dm(w, "J1", "1")                                   # «Soy nuevo» -> lesson step
    dm(w, "J1", "9")                                   # walks away before listening
    block = next(r for r in dm(w, "J1", "hablar mira") if r.block)
    assert "¿Qué me tocaba?" in block.text
    n = next(line.split(")")[0] for line in block.text.splitlines()
             if "¿Qué me tocaba?" in line)
    dm(w, "J1", n)
    assert w.pending["J1"].step == "moverse"


def test_talking_again_to_whom_you_are_talking_to_reminds():
    """Playtest 2026-09-25: «hablar Mira» mid-talk with Mira restarted her
    greeting — walking out and back in, mid-sentence."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    dm(w, "J1", "hablar mira")
    dm(w, "J1", "1")                                  # into the lesson
    out = dm(w, "J1", "hablar Mira")
    assert w.pending["J1"].step == "moverse"            # still where we were
    assert any("Sigues hablando" in r.text for r in out)
    assert not any("[fin]" in r.text for r in out)


def test_talking_to_someone_else_leaves_the_first_talk():
    w = new_world()
    with_char(w, "J1", location="taberna")
    dm(w, "J1", "hablar roque")
    out = dm(w, "J1", "hablar encapuchado")
    assert w.pending["J1"].source == "encapuchado"
    assert any("[fin]" in r.text for r in out)


def test_a_question_that_loops_back_is_not_asked_again():
    """Playtest 2026-09-25: after each answer Mira repeated «Última lección…»."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.update({"tutorial_iniciado", "tutorial_completo"})
    dm(w, "J1", "hablar mira")
    dm(w, "J1", "1")                                  # «Recuérdame cómo pelear»
    out = texts(dm(w, "J1", "1"))                    # «¿Cómo se pelea?» loops back
    assert "Última lección" not in out
    assert "9) Terminar" in out                        # the list is there to answer
    assert w.pending["J1"].step == "peligros"
