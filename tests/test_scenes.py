"""Public scenes and group decisions in adventures (Marco, playtest 2026-09-24).

`!hablar` on an adventure channel opens a scene the whole group hears; the
first to speak holds the voice, on a clock; decision points are answered by
EACH player present, with their own consequences, and a choice can send its
chooser to another room — disagreement becomes two paths.
"""

from engine import interaction, story
from engine.dispatch import handle_message
from engine.model import NpcPlacement
from engine.store import restore, snapshot
from helpers import load_all, new_world, with_char
from transport.base import Message


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _party_in(w, chapter, nodes=("J1", "J2")):
    """Two players inside la_bodega_del_cuervo, at `chapter`."""
    for n in nodes:
        with_char(w, n, name=n, location="plaza", hit_chance=100, attack=100)
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = w.running["la_bodega_del_cuervo"]
    if chapter != inst.current_chapter:
        story._enter_chapter(w, inst, chapter)
    return inst


def test_a_public_scene_is_heard_on_the_channel():
    w = new_world()
    _party_in(w, "la_guarida")
    replies = _ch(w, "J1", "guarida", "!hablar tolo")
    assert any(r.kind == "channel" and r.target == "guarida" and "Tolo" in r.text
               for r in replies)
    # The speaker reads it on the channel; no private copy for them.
    assert not any(r.kind == "dm" and r.target == "J1" and "Tolo" in r.text
                   for r in replies)


def test_a_decision_is_each_players_own():
    """Marco: no one earns fame (or blame) for typing fastest."""
    w = new_world()
    _party_in(w, "la_guarida")
    replies = _ch(w, "J1", "guarida", "!hablar tolo")
    assert any("Cada uno decide" in r.text for r in replies)
    assert w.pending["J1"].mode == w.pending["J2"].mode == "decision"
    out = _ch(w, "J1", "guarida", "!1")                   # J1 frees him
    assert "liberaste_a_tolo" in w.characters["J1"].flags
    assert "liberaste_a_tolo" not in w.characters["J2"].flags
    assert any(r.kind == "channel" and "J1: Cortarle" in r.text for r in out)
    assert w.pending["J2"].mode == "decision"            # J2's decision still waits
    _dm(w, "J2", "2")                                    # later, by DM
    assert "rep.abandono_al_aprendiz" in w.characters["J2"].flags
    assert "J2" not in w.pending


def test_a_second_speaker_listens_until_the_voice_lapses():
    w = new_world()
    inst = _party_in(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    assert "escucha la conversación de J1" in \
        " ".join(r.text for r in _ch(w, "J2", "guarida", "!hablar borin", now=1.0))
    assert "escucha" in " ".join(r.text for r in _ch(w, "J2", "guarida", "!1", now=2.0))
    lapse = w.campaign.turn_limit + 1
    silent = interaction.tick_scenes(w, lapse)
    assert any("se queda callado" in r.text for r in silent)
    assert interaction.tick_scenes(w, lapse + 1) == []   # announced once
    out = _ch(w, "J2", "guarida", "!1", now=lapse + 2)   # J2 takes the voice
    assert any("J2 toma la palabra" in r.text for r in out)
    assert interaction.scene_speaker(w, "guarida") == "J2"     # the voice is theirs now


def test_every_loop_runs_the_scene_clock():
    """The host, the terminal simulator and the RF scripts all tick through
    `dispatch.tick`; the simulator once had its own copy without the scene
    clock, so a silent voice never lapsed there."""
    from engine.dispatch import tick
    w = new_world()
    inst = _party_in(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    assert any("se queda callado" in r.text
               for r in tick(w, w.campaign.turn_limit + 1))


def test_world_channels_stay_private():
    w = new_world()
    with_char(w, "J1", location="taberna")
    replies = _ch(w, "J1", "taberna", "!hablar tabernero")
    assert replies[0].kind == "dm" and "solo en aventuras" in replies[0].text
    assert "J1" not in w.pending


def test_a_private_npc_refuses_the_scene():
    w = new_world()
    _party_in(w, "la_guarida")
    w.npcs["prisionero"].private = True
    replies = _ch(w, "J1", "guarida", "!hablar tolo")
    assert "a solas" in replies[0].text


def test_a_choice_can_send_its_chooser_elsewhere():
    """The bifurcation: who disagrees walks another path, not into a fight."""
    w = new_world()
    inst = _party_in(w, "el_patio")
    inst.chapter().npcs.append(NpcPlacement(npc="prisionero", location="patio"))
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "bodega"
    _ch(w, "J1", "patio", "!hablar tolo")
    _ch(w, "J1", "patio", "!1")
    out = _ch(w, "J2", "patio", "!2")
    assert w.characters["J1"].location == "patio"
    assert w.characters["J2"].location == "bodega"
    assert any(r.kind == "channel" and r.target == "bodega" and "llega" in r.text
               for r in out)


def test_scene_modes_survive_a_save():
    w = new_world()
    _party_in(w, "la_guarida")
    _ch(w, "J1", "guarida", "!hablar tolo")
    campaign, adventures, bestiary, npcs, quests, factions = load_all()
    w2 = restore(snapshot(w), campaign, {}, adventures, bestiary,
                 npcs=npcs, quests=quests, factions=factions)
    assert w2.pending["J2"].mode == "decision"


def test_hablar_again_mid_decision_reminds_instead_of_reopening():
    """Replay of the playtest path: J2 typed `!hablar tolo` after J1 had
    opened the decision — the whole scene was re-broadcast."""
    w = new_world()
    _party_in(w, "la_guarida")
    _ch(w, "J1", "guarida", "!hablar tolo")
    replies = _ch(w, "J2", "guarida", "!hablar tolo")
    assert all(r.kind == "dm" and r.target == "J2" for r in replies)
    assert any("Sigues hablando" in r.text for r in replies)
    assert w.pending["J1"].mode == "decision"            # J1's decision untouched


# --- review fixes (2026-09-24) -------------------------------------------

def test_a_bystander_gets_the_decision_by_dm():
    """A player reading only DMs must see that a decision waits on them."""
    w = new_world()
    _party_in(w, "la_guarida")
    replies = _ch(w, "J1", "guarida", "!hablar tolo")
    to_j2 = [r for r in replies if r.kind == "dm" and r.target == "J2"]
    assert any("espera tu decisión" in r.text for r in to_j2)
    assert any(r.block and "1)" in r.text for r in to_j2)


def test_a_hidden_speaker_steps_out_and_keeps_their_decision():
    w = new_world()
    _party_in(w, "la_guarida")
    w.characters["J1"].sneaking = True
    replies = _ch(w, "J1", "guarida", "!hablar tolo")
    assert not w.characters["J1"].sneaking
    assert any(r.kind == "channel" and "J1" in r.text and r is replies[0] for r in replies)
    assert w.pending["J1"].mode == "decision"


def test_a_speaker_who_left_leaves_no_ghost_scene():
    """Moved away by something that fires no dialogue hook: the next player
    starts their own conversation instead of 'listening' to a ghost."""
    w = new_world()
    inst = _party_in(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.characters["J1"].location = "plaza"          # e.g. sent home
    out = _ch(w, "J2", "guarida", "!hablar borin", now=1.0)
    assert not any("escucha" in r.text for r in out)
    assert interaction.scene_speaker(w, "guarida") == "J2"
    assert "J1" not in w.pending


def test_a_takeover_shows_the_new_voice_its_own_options():
    """The old speaker's gated options are not inherited: if the lists
    differ, the new speaker's number is not applied — they get their list."""
    w = new_world()
    inst = _party_in(w, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    pending = w.pending["J1"]
    pending.shown = pending.shown + [99]            # J1 "sees" one J2 can't
    lapse = w.campaign.turn_limit + 1
    out = _ch(w, "J2", "guarida", "!1", now=lapse)
    assert any("J2 toma la palabra" in r.text for r in out)
    assert 99 not in w.pending["J2"].shown
    assert any(r.block for r in out)                # their own list, to answer


def test_a_takeover_never_swallows_an_open_decision():
    w = new_world()
    inst = _party_in(w, "la_guarida")
    _ch(w, "J1", "guarida", "!hablar tolo")         # both hold a decision
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!1")                   # J1 decides; J2 still pending
    w.pending.pop("J1", None)
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    out = _ch(w, "J2", "guarida", "!hablar borin", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"].source == "prisionero"
    assert any("Sigues hablando" in r.text for r in out)


def _split_at_patio(w):
    inst = _party_in(w, "el_patio")
    inst.chapter().npcs.append(NpcPlacement(npc="prisionero", location="patio"))
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "bodega"
    _ch(w, "J1", "patio", "!hablar tolo")


def test_a_choice_cannot_walk_its_chooser_out_of_a_fight():
    from engine.state import CombatState
    w = new_world()
    _split_at_patio(w)
    w.combats["patio"] = CombatState(location="patio", order=["J2", "bandido"],
                                     adventure="la_bodega_del_cuervo")
    out = _ch(w, "J2", "patio", "!2")
    assert w.characters["J2"].location == "patio"
    assert any(r.target == "J2" and "combate" in r.text.lower() for r in out)


def test_a_choice_cannot_walk_its_chooser_out_of_a_cage():
    w = new_world()
    _split_at_patio(w)
    w.characters["J2"].flags.add("atrapado.red")
    _ch(w, "J2", "patio", "!2")
    assert w.characters["J2"].location == "patio"
