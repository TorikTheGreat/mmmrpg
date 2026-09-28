"""Interaction paths no test walked (coverage + mutmut, 2026-09-24).

Mostly the defensive and lifecycle branches of public scenes and dialogues:
what happens when the clock is missing, when nobody can see an option,
when the speaker leaves, dies, or the content changed underneath.
"""

from engine import interaction, story
from engine.dispatch import handle_message
from engine.model import InteractionOption, NpcPlacement
from engine.state import PendingDialogue
from helpers import new_world, with_char
from engine.message import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _party(w, chapter="la_guarida", nodes=("J1", "J2")):
    for n in nodes:
        with_char(w, n, name=n, location="plaza", hit_chance=100, attack=100)
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = w.running["la_bodega_del_cuervo"]
    if chapter != inst.current_chapter:
        story._enter_chapter(w, inst, chapter)
    return inst


def _with_borin(w, room="guarida"):
    w.running["la_bodega_del_cuervo"].chapter().npcs.append(
        NpcPlacement(npc="borin", location=room))


def _gate_all(w, npc, step, flag):
    for opt in w.npcs[npc].dialogue.steps[step].options:
        opt.conditions = [f"flag.{flag}"]


# --- the voice's clock ----------------------------------------------------

def test_a_restored_scene_restarts_its_clock():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.scene_deadlines.clear()                    # as after a restore: not saved
    out = _ch(w, "J2", "guarida", "!hablar borin", now=5000.0)
    assert any("escucha" in r.text for r in out)             # not lapsed: fresh clock
    assert w.scene_deadlines["guarida"] == 5000.0 + w.campaign.turn_limit


def test_a_clock_without_a_scene_is_cleaned_up():
    w = new_world()
    w.scene_deadlines["guarida"] = 10.0
    assert interaction.tick_scenes(w, 20.0) == []
    assert "guarida" not in w.scene_deadlines


def test_the_voice_lapses_exactly_at_the_deadline():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    silent = interaction.tick_scenes(w, float(w.campaign.turn_limit))
    assert any("se queda callado" in r.text and "J1" in r.text for r in silent)


# --- nobody can see an option ---------------------------------------------

def test_a_takeover_with_nothing_to_say_ends_the_scene():
    w = new_world()
    _party(w)
    _with_borin(w)
    _gate_all(w, "borin", "mostrador", "solo_j1")
    w.characters["J1"].flags.add("solo_j1")
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = _ch(w, "J2", "guarida", "!1", now=w.campaign.turn_limit + 1)
    assert any(r.kind == "channel" and "toma la palabra" in r.text for r in out)
    assert "guarida" not in w.scene_deadlines
    assert interaction.scene_speaker(w, "guarida") is None


def test_a_bystander_with_no_visible_choice_is_not_asked():
    w = new_world()
    _party(w)
    _gate_all(w, "prisionero", "atado", "solo_j1")
    w.characters["J1"].flags.add("solo_j1")
    _ch(w, "J1", "guarida", "!hablar tolo")
    assert w.pending["J1"].mode == "decision"
    assert "J2" not in w.pending


def test_a_public_talk_with_nothing_visible_ends_on_the_channel():
    w = new_world()
    _party(w)
    _with_borin(w)
    _gate_all(w, "borin", "mostrador", "nadie")
    out = _ch(w, "J1", "guarida", "!hablar borin")
    assert any(r.kind == "channel" and r.target == "guarida" for r in out)
    assert "J1" not in w.pending and "guarida" not in w.scene_deadlines


# --- the speaker goes away ------------------------------------------------

def test_walking_away_from_a_scene_ends_it():
    w = new_world()
    _party(w, chapter="el_patio")
    _with_borin(w, room="patio")
    for n in ("J1", "J2"):
        w.characters[n].location = "patio"
    _ch(w, "J1", "patio", "!hablar borin")
    assert "patio" in w.scene_deadlines
    _dm(w, "J1", "ir bodega")
    assert "patio" not in w.scene_deadlines


def test_a_dead_speaker_cannot_answer():
    w = new_world()
    with_char(w, "J1", location="tienda")
    _dm(w, "J1", "hablar borin")
    w.characters["J1"].hp = 0
    out = _dm(w, "J1", "1")
    assert "J1" not in w.pending
    assert out and out[0].kind == "dm"


def test_an_answer_from_elsewhere_ends_the_talk():
    w = new_world()
    with_char(w, "J1", location="tienda")
    _dm(w, "J1", "hablar borin")
    w.characters["J1"].location = "plaza"
    interaction.advance_dialogue(w, "J1", "1")
    assert "J1" not in w.pending


def test_a_talk_whose_step_vanished_ends_politely():
    w = new_world()
    with_char(w, "J1", location="tienda")
    _dm(w, "J1", "hablar borin")
    w.pending["J1"].step = "ya_no_existe"
    out = interaction.advance_dialogue(w, "J1", "1")
    assert "J1" not in w.pending and out[0].target == "J1"


# --- prologues, doors and reminders ----------------------------------------

def test_a_prologue_that_does_not_exist_does_nothing():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    assert interaction.start_prologue(w, "J1", char, "no_existe") == []


def test_one_adventure_at_a_time():
    w = new_world()
    _party(w, nodes=("J1",))
    char = w.characters["J1"]
    w.adventures["cripta_del_goblin"].prologue = w.adventures["la_bodega_del_cuervo"].prologue
    out = interaction.start_prologue(w, "J1", char, "cripta_del_goblin")
    assert out and out[0].target == "J1" and "J1" not in w.pending


def test_a_reminder_names_the_adventure_of_a_prologue():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("acepte_el_encargo")
    interaction.start_prologue(w, "J1", char, "la_bodega_del_cuervo")
    out = interaction.reminder(w, "J1")
    assert "La bodega del Cuervo" in out[0].text
    assert out[1].block


def test_no_reminder_without_an_open_question():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert interaction.reminder(w, "J1") == []


def test_a_step_without_options_sends_no_empty_list():
    from engine.model import InteractionStep
    replies = interaction.step_replies("J1", InteractionStep(id="s", prompt="Fin."), [])
    assert [r.text for r in replies] == ["Fin."]


def test_an_abandon_block_rolls_its_own_effects():
    w = new_world()
    _party(w, nodes=("J1",))
    char = w.characters["J1"]
    char.gold = 10
    w.adventures["la_bodega_del_cuervo"].on_abandon = InteractionOption(
        text="", effects={"gold": "-3"})
    _dm(w, "J1", "abandonar")
    assert char.gold == 7


# --- second mutmut pass ----------------------------------------------------------

def test_a_dialogue_option_can_found_a_settlement():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.faction = "milicia"
    from engine.state import QuestProgress
    char.quests["la_fundacion_del_faro"] = QuestProgress(objective=1, done=True)  # found_when
    opt = InteractionOption(text="Fundar.", lore="Se levantan los muros.",
                            found_settlement="el_faro")
    out = interaction.apply_block(w, "J1", char, opt)
    assert "el_faro" in w.founded
    assert any(r.kind == "channel" and r.target == "plaza" for r in out)   # announced
    assert any(r.kind == "dm" and "muros" in r.text for r in out)          # the lore too


def test_a_secret_key_comes_with_the_rest_of_the_answer():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    opt = InteractionOption(text="Aceptar.", lore="Ya eres cuervo.", give_channel="el_nido",
                            rotate_channel="el_nido")
    out = interaction.apply_block(w, "J1", char, opt)
    assert any("Ya eres cuervo" in r.text for r in out)
    assert any("nido" in r.text and r.kind == "dm" and "Ya eres" not in r.text for r in out)


def test_a_takeover_re_presents_the_question_on_the_channel():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = _ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert any(r.block for r in out)
    assert all(r.kind == "channel" and r.target == "guarida" for r in out)


def test_the_decision_dm_names_who_is_waiting():
    w = new_world()
    _party(w)
    out = _ch(w, "J1", "guarida", "!hablar tolo")
    waiting = [r for r in out if r.target == "J2" and "espera tu decisión" in r.text]
    assert waiting and waiting[0].text.startswith("Tolo")


def test_the_speaker_asking_again_is_reminded_privately():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = _ch(w, "J1", "guarida", "!hablar borin", now=1.0)
    assert all(r.kind == "dm" and r.target == "J1" for r in out)
    assert any("Sigues hablando" in r.text for r in out)


# --- code review, second pass (2026-09-24) -----------------------------------

def test_a_hidden_taker_steps_out():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.characters["J2"].sneaking = True
    out = _ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert not w.characters["J2"].sneaking
    assert interaction.scene_speaker(w, "guarida") == "J2"
    assert any(r.kind == "channel" and "J2" in r.text and "toma" not in r.text for r in out)


def test_taking_the_voice_never_erases_a_private_talk():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    mine = PendingDialogue(kind="npc", source="prisionero", step="atado", shown=[0, 1],
                           location="guarida")
    w.pending["J2"] = mine
    _ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"] is mine
    assert interaction.scene_speaker(w, "guarida") == "J1"


def test_a_stale_entry_does_not_end_a_live_scene():
    w = new_world()
    _party(w)
    _with_borin(w)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    ghost = PendingDialogue(kind="npc", source="borin", step="mostrador", shown=[0],
                            location="guarida", mode="scene")
    w.pending = {"GHOST": ghost, **w.pending}       # iterated first
    assert interaction.scene_speaker(w, "guarida") == "J1"
    assert "guarida" in w.scene_deadlines and "GHOST" not in w.pending
