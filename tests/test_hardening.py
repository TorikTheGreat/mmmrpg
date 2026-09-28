"""Tests that close the gaps a mutation run found (2026-09-24).

Each mutant below survived the whole suite until this file existed: the
behaviour was right, but nothing would have noticed it breaking.
"""

import pytest

from engine import delivery, interaction, names
from engine.delivery import PACKET_BUDGET, pack, split_text
from engine.dispatch import handle_message
from engine.errors import SaveError
from engine.mesh_host import HostSession
from engine.model import InteractionOption, InteractionStep, NpcPlacement
from engine.reply import Reply
from engine.state import PendingCreation, PendingDialogue
from engine.store import restore, snapshot
from helpers import CAMPAIGN, load_all, new_world, with_char
from transport.base import Message
from transport.sim import SimTransport


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _party_in_guarida(w, nodes=("J1", "J2")):
    from engine import story
    for n in nodes:
        with_char(w, n, name=n, location="plaza", hit_chance=100, attack=100)
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = w.running["la_bodega_del_cuervo"]
    story._enter_chapter(w, inst, "la_guarida")
    return inst


def _choice(w, node, text):
    """The number `node` must type to pick the option whose text starts so."""
    p = w.pending[node]
    step = interaction._graph_of(w, p).steps[p.step]
    return next(n for n, i in enumerate(p.shown, 1) if step.options[i].text.startswith(text))


# --- delivery -----------------------------------------------------------

class _W:
    def __init__(self):
        self.last_burst = {}


def test_exactly_two_dm_packets_are_numbered():
    w = _W()
    out = pack(w, [Reply("dm", "J1", "a" * 120), Reply("dm", "J1", "b" * 120)])
    assert [r.text[:6] for r in out] == ["[1/2] ", "[2/2] "]


def test_numbered_dm_packets_still_fit_the_budget():
    w = _W()
    long = " ".join(["palabra"] * 120)
    for r in pack(w, [Reply("dm", "J1", long)]):
        assert len(r.text.encode()) <= PACKET_BUDGET


def test_an_option_block_is_never_cut():
    w = _W()
    block = "\n".join(f"{n}) " + "x" * 40 for n in range(1, 6))    # > budget
    out = pack(w, [Reply("channel", "plaza", block, block=True)])
    assert [r.text for r in out] == [block]


def test_texts_that_exactly_fill_a_packet_share_it():
    w = _W()
    a, b = "a" * 100, "b" * (PACKET_BUDGET - 101)
    out = pack(w, [Reply("channel", "plaza", a), Reply("channel", "plaza", b)])
    assert [r.text for r in out] == [a + "\n" + b]


def test_a_long_line_is_cut_between_words():
    text = " ".join(f"w{n:03d}" for n in range(80))
    pieces = split_text(text, 47)          # not a multiple of a word: must back off
    assert len(pieces) > 1
    assert " ".join(pieces) == text


def test_a_resend_goes_out_exactly_as_it_was():
    w = _W()
    resend = [Reply("dm", "J1", "[1/2] x", packed=True), Reply("dm", "J1", "[2/2] y", packed=True)]
    assert [r.text for r in pack(w, resend)] == ["[1/2] x", "[2/2] y"]


# --- names --------------------------------------------------------------

def test_an_ambiguous_word_names_nothing():
    assert names.find("mira", [("a", "Mira Sol"), ("b", "Mira Luna")]) is None


def test_accents_are_ignored():
    assert names.find("Borín", [("x", "Borin el herrero")]) == "x"


def test_a_short_word_is_not_enough():
    assert names.find("de", [("x", "Tolo de Borin")]) is None


# --- items / abandon ----------------------------------------------------

def test_healing_stops_at_max_hp():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.hp = char.max_hp - 1
    char.inventory.append("pocion")
    _dm(w, "J1", "usar pocion")
    assert char.hp == char.max_hp


def test_a_caged_player_cannot_abandon_the_adventure():
    w = new_world()
    _party_in_guarida(w, ("J1",))
    w.characters["J1"].flags.add("atrapado.red")
    _dm(w, "J1", "abandonar")
    assert w.characters["J1"].adventure == "la_bodega_del_cuervo"


def test_abandoning_ends_any_open_conversation():
    w = new_world()
    _party_in_guarida(w, ("J1",))
    w.pending["J1"] = PendingDialogue(kind="npc", source="prisionero", step="atado",
                                      shown=[0, 1], location="guarida")
    interaction_abandon = __import__("engine.abandon", fromlist=["abandon"]).abandon
    interaction_abandon(w, "J1", w.characters["J1"], "")
    assert "J1" not in w.pending


# --- dispatch -----------------------------------------------------------

def test_a_number_from_another_room_does_not_answer_the_scene():
    w = new_world()
    _party_in_guarida(w)
    _ch(w, "J1", "guarida", "!hablar tolo")
    w.characters["J2"].location = "bodega"          # J2 is elsewhere now
    _ch(w, "J2", "guarida", "!1")
    assert "liberaste_a_tolo" not in w.characters["J2"].flags
    assert "J2" in w.pending                         # their decision still waits


def test_repetir_is_prose_while_describing_yourself():
    w = new_world(with_origins=True)
    _dm(w, "J1", "crear Ana")
    for _ in range(20):
        p = w.pending.get("J1")
        if not isinstance(p, PendingCreation) or p.stage == "describe":
            break
        _dm(w, "J1", "1")
    assert w.pending["J1"].stage == "describe"
    _dm(w, "J1", "repetir")
    assert w.characters["J1"].description == "repetir"


# --- scenes and decisions -----------------------------------------------

def test_a_takeover_with_a_different_list_applies_nothing():
    w = new_world()
    inst = _party_in_guarida(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin", now=0.0)
    w.pending["J1"].shown = w.pending["J1"].shown + [99]
    step_before = w.pending["J1"].step
    flags_before = set(w.characters["J2"].flags)
    out = _ch(w, "J2", "guarida", "!1", now=w.campaign.turn_limit + 1)
    assert w.pending["J2"].step == step_before
    assert w.characters["J2"].flags == flags_before
    assert any(r.block for r in out)


def test_a_hidden_bystander_is_not_asked():
    w = new_world()
    _party_in_guarida(w)
    w.characters["J2"].sneaking = True
    _ch(w, "J1", "guarida", "!hablar tolo")
    assert "J2" not in w.pending


def test_a_busy_bystander_keeps_their_own_conversation():
    w = new_world()
    _party_in_guarida(w)
    busy = PendingDialogue(kind="npc", source="borin", step="mostrador", shown=[0],
                           location="guarida")
    w.pending["J2"] = busy
    _ch(w, "J1", "guarida", "!hablar tolo")
    assert w.pending["J2"] is busy


def test_a_private_choice_is_not_announced():
    w = new_world()
    _party_in_guarida(w)
    w.npcs["prisionero"].dialogue.steps["atado"].private_choice = True
    _ch(w, "J1", "guarida", "!hablar tolo")
    out = _ch(w, "J1", "guarida", "!1")
    assert not any(r.kind == "channel" and r.text.startswith("J1: ") for r in out)


def test_after_a_decision_the_path_continues_in_private():
    w = new_world()
    _party_in_guarida(w)
    graph = w.npcs["prisionero"].dialogue
    graph.steps["despues"] = InteractionStep(
        id="despues", prompt="Tolo te susurra algo solo a ti.",
        options=[InteractionOption(text="Asentir.")])
    graph.steps["atado"].options[0].next = "despues"
    _ch(w, "J1", "guarida", "!hablar tolo")
    out = _ch(w, "J1", "guarida", "!1")
    assert any(r.kind == "dm" and "susurra" in r.text for r in out)
    assert not any(r.kind == "channel" and "susurra" in r.text for r in out)
    out = _dm(w, "J1", "1")                          # answered in private...
    assert not any(r.kind == "channel" for r in out)  # ...nobody hears it


def test_a_choice_cannot_move_you_to_a_room_you_cannot_reach():
    w = new_world()
    _party_in_guarida(w)
    w.npcs["prisionero"].dialogue.steps["atado"].options[1].move_to = "plaza"
    _ch(w, "J1", "guarida", "!hablar tolo")
    _ch(w, "J2", "guarida", "!2")
    assert w.characters["J2"].location == "guarida"


def test_a_public_scene_narrates_on_the_channel():
    w = new_world()
    inst = _party_in_guarida(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin")
    out = _ch(w, "J1", "guarida", "!9")              # leaving: Borin's farewell, aloud
    assert any(r.kind == "channel" and "gruñe" in r.text and "[fin]" in r.text for r in out)


# --- loader / store -----------------------------------------------------

def test_an_adventure_channel_with_capitals_is_refused(tmp_path):
    from engine.errors import ContentError
    from engine.loader import load_campaign
    bad = tmp_path / "c.toml"
    bad.write_text(CAMPAIGN.read_text().replace('adventure_channel = "aventura"',
                                                'adventure_channel = "Sala"'))
    with pytest.raises(ContentError, match="lowercase"):
        load_campaign(bad)


def test_a_save_wearing_what_it_does_not_carry_is_refused():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.equipped = {"arma": "espada_corta"}           # not in the inventory
    campaign, adventures, bestiary, npcs, quests, factions = load_all()
    with pytest.raises(SaveError, match="does not carry"):
        restore(snapshot(w), campaign, {}, adventures, bestiary,
                npcs=npcs, quests=quests, factions=factions)


# --- host ---------------------------------------------------------------

class _Radio(SimTransport):
    def __init__(self):
        super().__init__()
        self.lost = False

    def close(self):
        pass


def test_salvaged_messages_are_delivered_once(tmp_path, monkeypatch):
    import engine.mesh_host as host
    monkeypatch.setattr(host, "REPLY_DELAY", 0)
    first, second, third = _Radio(), _Radio(), _Radio()
    s = HostSession.boot(CAMPAIGN, transport=first, save_path=tmp_path / "s.json")
    s.port = "/dev/fake"
    radios = [second, third]
    s.opener = lambda: radios.pop(0)
    first.inject(Message("J1", "dm", None, "DM", "ayuda"))
    first.lost = True
    s.pump_once(now=0.0)
    second.lost = True                               # drops again before reading
    s.pump_once(now=100.0)
    # processed on the first reopen; a second drop must not replay it
    answers = [m for r in (second, third) for m in r.outbox if m.to == "J1"]
    assert len(answers) == 1


def test_reconnect_waits_grow(tmp_path):
    old = _Radio()
    s = HostSession.boot(CAMPAIGN, transport=old, save_path=tmp_path / "s.json")
    s.port = "/dev/fake"
    tries = []
    s.opener = lambda: tries.append(1)
    old.lost = True
    s.pump_once(now=0.0)          # try 1; next wait 5 s, then doubling
    s.pump_once(now=6.0)          # try 2; the wait after it is longer
    s.pump_once(now=12.0)         # too soon for the doubled wait
    assert len(tries) == 2


def test_the_host_announces_a_silent_speaker(tmp_path):
    s = HostSession.boot(CAMPAIGN, transport=SimTransport(), save_path=tmp_path / "s.json")
    w = s.world
    inst = _party_in_guarida(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    handle_message(w, Message("J1", "channel", "guarida", None, "!hablar borin"), 0.0)
    s.transport.outbox.clear()
    s.pump_once(now=w.campaign.turn_limit + 1)
    assert any("se queda callado" in m.text for m in s.transport.outbox)


# --- invariants (mutmut run 2026-09-24) ---------------------------------

@pytest.mark.parametrize("kind, target, text", [
    ("DM", "J1", "x"), (None, "J1", "x"), ("dm", "", "x"), ("dm", None, "x"),
    ("channel", "plaza", None),
])
def test_a_malformed_reply_is_refused_at_birth(kind, target, text):
    with pytest.raises(ValueError):
        Reply(kind, target, text)


@pytest.mark.parametrize("error", ["ContentError", "SaveError"])
def test_human_errors_need_a_message(error):
    import engine.errors as errors
    cls = getattr(errors, error)
    with pytest.raises(TypeError):
        cls(None)
    assert str(cls("fichero x: falta 'id'")) == "fichero x: falta 'id'"


def test_gm_errors_need_a_message():
    from engine.gm import GmError
    with pytest.raises(TypeError):
        GmError("")


def test_gm_refuses_unknown_references_but_never_hides_engine_bugs(monkeypatch):
    from engine import gm, raids
    w = new_world()
    with pytest.raises(gm.GmError, match="no raid"):
        gm.force_raid(w, "nadie", 0.0)
    with pytest.raises(gm.GmError, match="no fight"):
        gm.expire_turn(w, "plaza", 0.0)
    if w.campaign.raids:
        def broken(*a, **k):
            raise ValueError("Reply needs a target")
        monkeypatch.setattr(raids, "force", broken)
        with pytest.raises(ValueError, match="target"):
            gm.force_raid(w, w.campaign.raids[0].id, 0.0)


def test_the_completion_warning_measures_the_real_message():
    import engine.loader as L
    from engine.loader import load_content
    c = load_content(CAMPAIGN)
    def warned():
        w = L.content_warnings(c.campaign, c.adventures, c.npcs, c.origins, c.quests, c.factions)
        return [x for x in w if "completion message" in x]
    assert warned() == []
    quest = c.quests["el_hierro_de_borin"]
    quest.complete_give_items = ["espada_corta"] * 12      # no effects, many items
    assert warned()
