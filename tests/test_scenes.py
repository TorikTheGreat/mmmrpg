"""Public scenes and group decisions in adventures (Marco, playtest 2026-09-24).

`!hablar` on an adventure channel opens a scene the whole group hears; the
first to speak holds the voice, on a clock; decision points are answered by
EACH player present, with their own consequences, and a choice can send its
chooser to another room — disagreement becomes two paths.
"""

from mmmrpg.engine import interaction
from mmmrpg.engine.model import InteractionOption, InteractionStep, NpcPlacement
from mmmrpg.engine.saves import restore, snapshot
from helpers import ch, content_of, dm, new_world, party_in_bodega, with_char
from mmmrpg.engine.state import PendingDialogue


def test_a_public_scene_is_heard_on_the_channel():
    w = new_world()
    party_in_bodega(w, "la_guarida")
    replies = ch(w, "J1", "guarida", "!hablar tolo")
    assert any(r.kind == "channel" and r.target == "guarida" and "Tolo" in r.text
               for r in replies)
    # The speaker reads it on the channel; no private copy for them.
    assert not any(r.kind == "dm" and r.target == "J1" and "Tolo" in r.text
                   for r in replies)


def test_a_decision_is_each_players_own():
    """Marco: no one earns fame (or blame) for typing fastest."""
    w = new_world()
    party_in_bodega(w, "la_guarida")
    replies = ch(w, "J1", "guarida", "!hablar tolo")
    assert any("Cada uno decide" in r.text for r in replies)
    assert w.pending["J1"].mode == w.pending["J2"].mode == "decision"
    out = ch(w, "J1", "guarida", "!1")                   # J1 frees him
    assert "liberaste_a_tolo" in w.characters["J1"].flags
    assert "liberaste_a_tolo" not in w.characters["J2"].flags
    assert any(r.kind == "channel" and "J1: Cortarle" in r.text for r in out)
    assert w.pending["J2"].mode == "decision"            # J2's decision still waits
    dm(w, "J2", "2")                                    # later, by DM
    assert "rep.abandono_al_aprendiz" in w.characters["J2"].flags
    assert "J2" not in w.pending


def test_a_second_speaker_listens_until_the_voice_lapses():
    w = new_world()
    inst = party_in_bodega(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    assert "escucha la conversación de J1" in \
        " ".join(r.text for r in ch(w, "J2", "guarida", "!hablar borin", now=1.0))
    assert "escucha" in " ".join(r.text for r in ch(w, "J2", "guarida", "!1", now=2.0))
    lapse = w.campaign.turn_limit + 1
    silent = interaction.tick_scenes(w, lapse)
    assert any("se queda callado" in r.text for r in silent)
    assert interaction.tick_scenes(w, lapse + 1) == []   # announced once
    out = ch(w, "J2", "guarida", "!1", now=lapse + 2)   # J2 takes the voice
    assert any("J2 toma la palabra" in r.text for r in out)
    assert interaction.scene_speaker(w, "guarida") == "J2"     # the voice is theirs now


def test_every_loop_runs_the_scene_clock():
    """The host, the terminal simulator and the RF scripts all tick through
    `dispatch.tick`; the simulator once had its own copy without the scene
    clock, so a silent voice never lapsed there."""
    from mmmrpg.engine.dispatch import tick
    w = new_world()
    inst = party_in_bodega(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    assert any("se queda callado" in r.text
               for r in tick(w, w.campaign.turn_limit + 1))


def test_world_channels_stay_private():
    w = new_world()
    with_char(w, "J1", location="taberna")
    replies = ch(w, "J1", "taberna", "!hablar tabernero")
    assert replies[0].kind == "dm" and "solo en aventuras" in replies[0].text
    assert "J1" not in w.pending


def test_a_private_npc_refuses_the_scene():
    w = new_world()
    party_in_bodega(w, "la_guarida")
    w.npcs["prisionero"].private = True
    replies = ch(w, "J1", "guarida", "!hablar tolo")
    assert "a solas" in replies[0].text


def test_a_choice_can_send_its_chooser_elsewhere():
    """The bifurcation: who disagrees walks another path, not into a fight."""
    w = new_world()
    inst = party_in_bodega(w, "el_patio")
    inst.chapter().npcs.append(NpcPlacement(npc="prisionero", location="patio"))
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "bodega"
    ch(w, "J1", "patio", "!hablar tolo")
    ch(w, "J1", "patio", "!1")
    out = ch(w, "J2", "patio", "!2")
    assert w.characters["J1"].location == "patio"
    assert w.characters["J2"].location == "bodega"
    assert any(r.kind == "channel" and r.target == "bodega" and "llega" in r.text
               for r in out)


def test_scene_modes_survive_a_save():
    w = new_world()
    party_in_bodega(w, "la_guarida")
    ch(w, "J1", "guarida", "!hablar tolo")
    w2 = restore(snapshot(w), content_of(w))
    assert w2.pending["J2"].mode == "decision"


def test_hablar_again_mid_decision_reminds_instead_of_reopening():
    """Replay of the playtest path: J2 typed `!hablar tolo` after J1 had
    opened the decision — the whole scene was re-broadcast."""
    w = new_world()
    party_in_bodega(w, "la_guarida")
    ch(w, "J1", "guarida", "!hablar tolo")
    replies = ch(w, "J2", "guarida", "!hablar tolo")
    assert all(r.kind == "dm" and r.target == "J2" for r in replies)
    assert any("Sigues hablando" in r.text for r in replies)
    assert w.pending["J1"].mode == "decision"            # J1's decision untouched


# --- review fixes (2026-09-24) -------------------------------------------

def test_a_bystander_gets_the_decision_by_dm():
    """A player reading only DMs must see that a decision waits on them."""
    w = new_world()
    party_in_bodega(w, "la_guarida")
    replies = ch(w, "J1", "guarida", "!hablar tolo")
    to_j2 = [r for r in replies if r.kind == "dm" and r.target == "J2"]
    assert any("espera tu decisión" in r.text for r in to_j2)
    assert any(r.block and "1)" in r.text for r in to_j2)


def test_a_hidden_speaker_steps_out_and_keeps_their_decision():
    w = new_world()
    party_in_bodega(w, "la_guarida")
    w.characters["J1"].sneaking = True
    replies = ch(w, "J1", "guarida", "!hablar tolo")
    assert not w.characters["J1"].sneaking
    assert any(r.kind == "channel" and "J1" in r.text and r is replies[0] for r in replies)
    assert w.pending["J1"].mode == "decision"


def test_a_speaker_who_left_leaves_no_ghost_scene():
    """Moved away by something that fires no dialogue hook: the next player
    starts their own conversation instead of 'listening' to a ghost."""
    w = new_world()
    inst = party_in_bodega(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.characters["J1"].location = "plaza"          # e.g. sent home
    out = ch(w, "J2", "guarida", "!hablar borin", now=1.0)
    assert not any("escucha" in r.text for r in out)
    assert interaction.scene_speaker(w, "guarida") == "J2"
    assert "J1" not in w.pending


def test_a_takeover_shows_the_new_voice_its_own_options():
    """The old speaker's gated options are not inherited: if the lists
    differ, the new speaker's number is not applied — they get their list."""
    w = new_world()
    inst = party_in_bodega(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    pending = w.pending["J1"]
    pending.shown = pending.shown + [99]            # J1 "sees" one J2 can't
    lapse = w.campaign.turn_limit + 1
    out = ch(w, "J2", "guarida", "!1", now=lapse)
    assert any("J2 toma la palabra" in r.text for r in out)
    assert 99 not in w.pending["J2"].shown
    assert any(r.block for r in out)                # their own list, to answer


def test_a_takeover_never_swallows_an_open_decision():
    w = new_world()
    inst = party_in_bodega(w, "la_guarida")
    ch(w, "J1", "guarida", "!hablar tolo")         # both hold a decision
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!1")                   # J1 decides; J2 still pending
    w.pending.pop("J1", None)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"].source == "prisionero"
    assert any("Sigues hablando" in r.text for r in out)


def _split_at_patio(w):
    inst = party_in_bodega(w, "el_patio")
    inst.chapter().npcs.append(NpcPlacement(npc="prisionero", location="patio"))
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "bodega"
    ch(w, "J1", "patio", "!hablar tolo")


def test_a_choice_cannot_walk_its_chooser_out_of_a_fight():
    from mmmrpg.engine.state import CombatState
    w = new_world()
    _split_at_patio(w)
    w.combats["patio"] = CombatState(location="patio", order=["J2", "bandido"],
                                     adventure="la_bodega_del_cuervo")
    out = ch(w, "J2", "patio", "!2")
    assert w.characters["J2"].location == "patio"
    assert any(r.target == "J2" and "combate" in r.text.lower() for r in out)


def test_a_choice_cannot_walk_its_chooser_out_of_a_cage():
    w = new_world()
    _split_at_patio(w)
    w.characters["J2"].flags.add("trapped.red")
    ch(w, "J2", "patio", "!2")
    assert w.characters["J2"].location == "patio"


# --- the voice's clock -------------------------------------------------------

def _with_borin(w, room="guarida"):
    w.running["la_bodega_del_cuervo"].chapter().npcs.append(
        NpcPlacement(npc="borin", location=room))


def test_a_restored_scene_restarts_its_clock():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.scene_deadlines.clear()                    # as after a restore: not saved
    out = ch(w, "J2", "guarida", "!hablar borin", now=5000.0)
    assert any("escucha" in r.text for r in out)             # not lapsed: fresh clock
    assert w.scene_deadlines["guarida"] == 5000.0 + w.campaign.turn_limit


def test_a_clock_without_a_scene_is_cleaned_up():
    w = new_world()
    w.scene_deadlines["guarida"] = 10.0
    assert interaction.tick_scenes(w, 20.0) == []
    assert "guarida" not in w.scene_deadlines


def test_the_voice_lapses_exactly_at_the_deadline():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    silent = interaction.tick_scenes(w, float(w.campaign.turn_limit))
    assert any("se queda callado" in r.text and "J1" in r.text for r in silent)


# --- taking the voice ---------------------------------------------------------

def test_a_takeover_with_a_different_list_applies_nothing():
    w = new_world()
    inst = party_in_bodega(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.pending["J1"].shown = w.pending["J1"].shown + [99]
    step_before = w.pending["J1"].step
    flags_before = set(w.characters["J2"].flags)
    out = ch(w, "J2", "guarida", "!1", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"].step == step_before
    assert w.characters["J2"].flags == flags_before
    assert any(r.block for r in out)


def _gate_all(w, npc, step, flag):
    for opt in w.npcs[npc].dialogue.steps[step].options:
        opt.conditions = [f"flag.{flag}"]


def test_a_takeover_with_nothing_to_say_ends_the_scene():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    _gate_all(w, "borin", "mostrador", "solo_j1")
    w.characters["J1"].flags.add("solo_j1")
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = ch(w, "J2", "guarida", "!1", now=w.campaign.turn_limit + 1)
    assert any(r.kind == "channel" and "toma la palabra" in r.text for r in out)
    assert "guarida" not in w.scene_deadlines
    assert interaction.scene_speaker(w, "guarida") is None


def test_a_takeover_re_presents_the_question_on_the_channel():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert any(r.block for r in out)
    assert all(r.kind == "channel" and r.target == "guarida" for r in out)


def test_the_speaker_asking_again_is_reminded_privately():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = ch(w, "J1", "guarida", "!hablar borin", now=1.0)
    assert all(r.kind == "dm" and r.target == "J1" for r in out)
    assert any("Sigues hablando" in r.text for r in out)


def test_a_hidden_taker_steps_out():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.characters["J2"].sneaking = True
    out = ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert not w.characters["J2"].sneaking
    assert interaction.scene_speaker(w, "guarida") == "J2"
    assert any(r.kind == "channel" and "J2" in r.text and "toma" not in r.text for r in out)


def test_taking_the_voice_never_erases_a_private_talk():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    mine = PendingDialogue(kind="npc", source="prisionero", step="atado", shown=[0, 1],
                           location="guarida")
    w.pending["J2"] = mine
    ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"] is mine
    assert interaction.scene_speaker(w, "guarida") == "J1"


def test_a_stale_entry_does_not_end_a_live_scene():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    ghost = PendingDialogue(kind="npc", source="borin", step="mostrador", shown=[0],
                            location="guarida", mode="scene")
    w.pending = {"GHOST": ghost, **w.pending}       # iterated first
    assert interaction.scene_speaker(w, "guarida") == "J1"
    assert "guarida" in w.scene_deadlines and "GHOST" not in w.pending


# --- bystanders and decisions --------------------------------------------------

def test_a_hidden_bystander_is_not_asked():
    w = new_world()
    party_in_bodega(w)
    w.characters["J2"].sneaking = True
    ch(w, "J1", "guarida", "!hablar tolo")
    assert "J2" not in w.pending


def test_a_busy_bystander_keeps_their_own_conversation():
    w = new_world()
    party_in_bodega(w)
    busy = PendingDialogue(kind="npc", source="borin", step="mostrador", shown=[0],
                           location="guarida")
    w.pending["J2"] = busy
    ch(w, "J1", "guarida", "!hablar tolo")
    assert w.pending["J2"] is busy


def test_a_bystander_with_no_visible_choice_is_not_asked():
    w = new_world()
    party_in_bodega(w)
    _gate_all(w, "prisionero", "atado", "solo_j1")
    w.characters["J1"].flags.add("solo_j1")
    ch(w, "J1", "guarida", "!hablar tolo")
    assert w.pending["J1"].mode == "decision"
    assert "J2" not in w.pending


def test_the_decision_dm_names_who_is_waiting():
    w = new_world()
    party_in_bodega(w)
    out = ch(w, "J1", "guarida", "!hablar tolo")
    waiting = [r for r in out if r.target == "J2" and "espera tu decisión" in r.text]
    assert waiting and waiting[0].text.startswith("Tolo")


def test_a_number_from_another_room_does_not_answer_the_scene():
    w = new_world()
    party_in_bodega(w)
    ch(w, "J1", "guarida", "!hablar tolo")
    w.characters["J2"].location = "bodega"          # J2 is elsewhere now
    ch(w, "J2", "guarida", "!1")
    assert "liberaste_a_tolo" not in w.characters["J2"].flags
    assert "J2" in w.pending                         # their decision still waits


def test_a_private_choice_is_not_announced():
    w = new_world()
    party_in_bodega(w)
    w.npcs["prisionero"].dialogue.steps["atado"].private_choice = True
    ch(w, "J1", "guarida", "!hablar tolo")
    out = ch(w, "J1", "guarida", "!1")
    assert not any(r.kind == "channel" and r.text.startswith("J1: ") for r in out)


def test_after_a_decision_the_path_continues_in_private():
    w = new_world()
    party_in_bodega(w)
    graph = w.npcs["prisionero"].dialogue
    graph.steps["despues"] = InteractionStep(
        id="despues", prompt="Tolo te susurra algo solo a ti.",
        options=[InteractionOption(text="Asentir.")])
    graph.steps["atado"].options[0].next = "despues"
    ch(w, "J1", "guarida", "!hablar tolo")
    out = ch(w, "J1", "guarida", "!1")
    assert any(r.kind == "dm" and "susurra" in r.text for r in out)
    assert not any(r.kind == "channel" and "susurra" in r.text for r in out)
    out = dm(w, "J1", "1")                          # answered in private...
    assert not any(r.kind == "channel" for r in out)  # ...nobody hears it


def test_a_choice_cannot_move_you_to_a_room_you_cannot_reach():
    w = new_world()
    party_in_bodega(w)
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "plaza"
    ch(w, "J1", "guarida", "!hablar tolo")
    ch(w, "J2", "guarida", "!2")
    assert w.characters["J2"].location == "guarida"


# --- how a scene ends ------------------------------------------------------------

def test_a_public_scene_narrates_on_the_channel():
    w = new_world()
    inst = party_in_bodega(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin")
    out = ch(w, "J1", "guarida", "!9")              # leaving: Borin's farewell, aloud
    assert any(r.kind == "channel" and "gruñe" in r.text and "[fin]" in r.text for r in out)


def test_ending_a_public_scene_is_said_on_the_channel():
    from mmmrpg.engine import story
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, name=n, location="plaza")
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = w.running["la_bodega_del_cuervo"]
    story._enter_chapter(w, inst, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin")
    out = ch(w, "J1", "guarida", "!9")
    assert any(r.kind == "channel" and "J1 termina la conversación" in r.text for r in out)
    assert "guarida" not in w.scene_deadlines


def test_a_public_talk_with_nothing_visible_ends_on_the_channel():
    w = new_world()
    party_in_bodega(w)
    _with_borin(w)
    _gate_all(w, "borin", "mostrador", "nadie")
    out = ch(w, "J1", "guarida", "!hablar borin")
    assert any(r.kind == "channel" and r.target == "guarida" for r in out)
    assert "J1" not in w.pending and "guarida" not in w.scene_deadlines


def test_walking_away_from_a_scene_ends_it():
    w = new_world()
    party_in_bodega(w, chapter="el_patio")
    _with_borin(w, room="patio")
    for n in ("J1", "J2"):
        w.characters[n].location = "patio"
    ch(w, "J1", "patio", "!hablar borin")
    assert "patio" in w.scene_deadlines
    dm(w, "J1", "ir bodega")
    assert "patio" not in w.scene_deadlines
