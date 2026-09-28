"""Fixes from the first real-radio playtest (T-Deck vs T-Beam, 2026-09-24).

Each test names the moment that motivated it — see
design_docs/playtest_notas.md for the full notes.
"""

import pytest

from engine.dispatch import handle_message
from engine.loader import content_warnings, load_content
from helpers import CAMPAIGN, enter_adventure, load_all, new_world, with_char
from engine.message import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _ch(w, node, room, text, now=0.0):
    return handle_message(w, Message(node, "channel", room, None, text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


# --- names: type what you read ------------------------------------------

def test_talking_by_name_and_with_a_capital_works():
    """`hablar Mira`, `hablar Borin` and `hablar Tolo` all failed."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "pregonera" in _texts(_dm(w, "J1", "hablar Mira")).lower()
    _dm(w, "J1", "ir tienda")
    assert "borin" in _texts(_dm(w, "J1", "hablar Borin")).lower()


def test_names_ignore_accents_and_rooms_resolve_by_name():
    w = new_world()
    with_char(w, "J1", location="tienda", gold=50)
    assert "Compras" in _texts(_dm(w, "J1", "comprar Pocion"))
    _dm(w, "J1", "ir Plaza")
    assert w.characters["J1"].location == "plaza"


def test_attacking_by_the_creatures_name():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    replies = _ch(w, "J1", "cripta", "!atacar Goblin")
    assert "golpea" in _texts(replies)


# --- repeating ----------------------------------------------------------

def test_bang_bang_repeats_the_last_command_same_medium():
    w = new_world()
    with_char(w, "J1", location="plaza", hit_chance=100, attack=1)
    enter_adventure(w, "J1")
    _ch(w, "J1", "cripta", "!atacar goblin")
    hp = w.running["cripta_del_goblin"].monsters["goblin"].hp
    w.combats["cripta"].current = w.combats["cripta"].order.index("J1")
    _ch(w, "J1", "cripta", "!!")
    assert w.running["cripta_del_goblin"].monsters["goblin"].hp < hp


def test_bang_bang_with_no_history_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    assert "nada que repetir" in _texts(_dm(w, "J1", "!!")).lower()


def test_repetir_resends_the_last_dm_burst_verbatim():
    w = new_world()
    with_char(w, "J1", location="plaza")
    w.last_burst["J1"] = ["[1/2] primera", "[2/2] segunda"]
    replies = _dm(w, "J1", "repetir")
    assert [r.text for r in replies] == ["[1/2] primera", "[2/2] segunda"]
    assert all(r.packed for r in replies)          # delivery won't re-number them


def test_repetir_works_mid_conversation_without_ending_it():
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar pregonera")
    w.last_burst["J1"] = ["lo último"]
    _dm(w, "J1", "repetir")
    assert "J1" in w.pending


# --- looking without walking away ----------------------------------------

def test_checking_your_sheet_keeps_the_conversation_open():
    """Marco: before accepting a quest you must be able to check if you're
    ready. `estado` closed the talk with Mira."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar pregonera")
    for command in ("estado", "inventario", "misiones", "ayuda", "canales"):
        replies = _dm(w, "J1", command)
        assert "J1" in w.pending, command
        assert "Sigues hablando con Mira" in _texts(replies), command
        assert any(r.block and "1)" in r.text for r in replies), command
    _dm(w, "J1", "1")                              # and the answer still lands
    assert "primeros_pasos" in w.characters["J1"].quests


def test_acting_still_ends_the_conversation():
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar pregonera")
    _dm(w, "J1", "ir tienda")
    assert "J1" not in w.pending


# --- the views ----------------------------------------------------------

def test_quests_shows_active_and_done_separately():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar pregonera")
    _dm(w, "J1", "1")
    char.quests["primeros_pasos"].done = True
    assert "primeros pasos" not in _texts(_dm(w, "J1", "misiones")).lower()
    assert "primeros pasos" in _texts(_dm(w, "J1", "misiones cumplidas")).lower()


def test_status_says_where_you_are():
    w = new_world()
    with_char(w, "J1", location="tienda")
    assert "en Tienda de Borin" in _texts(_dm(w, "J1", "estado"))


def test_look_shows_exits_and_creatures():
    """Arriving at the bodega showed two descriptions and no way forward;
    `mirar` said «Estás solo aquí» with a bandit in the room."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    text = _texts(_dm(w, "J1", "mirar"))
    assert "Hay aquí: Goblin" in text
    assert "puedes ir a" in text.lower()


def test_a_newborn_is_told_where_to_start():
    w = new_world(with_origins=True)
    _dm(w, "J1", "crear Ana")
    _dm(w, "J1", "1")
    while "J1" in w.pending and w.pending["J1"].stage == "step":
        replies = _dm(w, "J1", "1")
    replies = _dm(w, "J1", "-")
    assert "hablar Mira" in _texts(replies)


# --- content hygiene ----------------------------------------------------

def _warnings(c):
    return content_warnings(c.campaign, c.adventures, c.npcs, c.origins,
                            c.quests, c.factions)


def test_non_latin1_text_is_warned():
    """The T-Deck showed nothing where the em dash was."""
    c = load_content(CAMPAIGN)
    c.npcs["borin"].description = "Tendero — y herrero"
    assert any("borin" in w and "Latin-1" in w for w in _warnings(c))


def test_an_option_list_that_cannot_fit_one_packet_is_warned():
    c = load_content(CAMPAIGN)
    step = c.npcs["borin"].dialogue.steps[c.npcs["borin"].dialogue.start]
    step.options[0].text = "x" * 200
    assert any("option list" in w for w in _warnings(c))


def test_the_npc_introduction_counts_toward_the_narrative():
    """Borin's opening (intro + prompt + options) crossed the packet and the
    budget check never saw the intro."""
    c = load_content(CAMPAIGN)
    c.npcs["borin"].description = "y" * 170
    assert any("borin" in w and "narrative" in w for w in _warnings(c))


# --- usar: the potion finally does something ----------------------------

def test_using_a_potion_heals_and_spends_it():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("pocion")
    char.hp = 5
    replies = _dm(w, "J1", "usar Pocion")
    assert char.hp == 11                            # heal = 6 in the demo shop
    assert "pocion" not in char.inventory
    assert "recuperas 6 PV" in _texts(replies)


def test_using_at_full_health_keeps_the_potion():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("pocion")
    _dm(w, "J1", "usar pocion")
    assert "pocion" in char.inventory


def test_a_potion_in_combat_is_your_turns_action():
    """Marco: using an item in a fight spends the turn («¿curo o pego?»)."""
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("pocion")
    _ch(w, "J1", "cripta", "!atacar goblin")        # opens the fight
    fight = w.combats["cripta"]
    fight.current = fight.order.index("J1")
    char.hp = 3
    replies = _ch(w, "J1", "cripta", "!usar pocion")
    text = _texts(replies)
    assert "usa Poción" in text and "pocion" not in char.inventory
    # The turn passed: the goblin acted, and the machine announced J1 again.
    assert text.index("usa Poción") < text.index("Goblin")
    assert "Turno de" in text


def test_a_potion_off_turn_is_refused():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    char.inventory.append("pocion")
    _ch(w, "J1", "cripta", "!atacar goblin")
    fight = w.combats["cripta"]
    fight.current = fight.order.index("goblin")
    char.hp = 3
    assert "no es tu turno" in _texts(_ch(w, "J1", "cripta", "!usar pocion"))
    assert "pocion" in char.inventory


def test_using_equipment_points_to_equipar():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory.append("espada_corta")
    assert "equipar espada_corta" in _texts(_dm(w, "J1", "usar espada"))
    assert "espada_corta" in char.inventory


# --- abandonar: always allowed, the cost is content ----------------------

def test_abandoning_an_adventure_returns_you_home_and_marks_you():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    replies = _dm(w, "J1", "abandonar")
    assert char.adventure == "" and char.location == "plaza"
    assert "abandoned.cripta_del_goblin" in char.flags
    assert "cripta_del_goblin" not in w.running    # the last one out closes it
    assert any(r.kind == "channel" and r.target == "plaza" for r in replies)


def test_the_designer_decides_what_abandoning_costs():
    from engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    w.adventures["cripta_del_goblin"].on_abandon = InteractionOption(
        text="", lore="El pueblo te ve volver con las manos vacías.",
        set_flags=["rep.cobarde"], announce="Alguien huye de la cripta.")
    enter_adventure(w, "J1")
    replies = _dm(w, "J1", "abandonar")
    assert "rep.cobarde" in char.flags
    assert "manos vacías" in _texts(replies)
    assert any(r.target == "cripta" and "huye" in r.text for r in replies)


def test_no_abandoning_mid_fight():
    w = new_world()
    char = with_char(w, "J1", location="plaza", hit_chance=0)
    enter_adventure(w, "J1")
    _ch(w, "J1", "cripta", "!atacar goblin")
    assert "combate" in _texts(_dm(w, "J1", "abandonar"))
    assert char.adventure == "cripta_del_goblin"


def test_an_abandoned_quest_does_not_restart_by_itself():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.add("defeated.goblin")                 # fama_de_cazador's start_when
    _dm(w, "J1", "estado")                          # any command runs the sweep
    assert "fama_de_cazador" in char.quests
    _dm(w, "J1", "abandonar fama de cazador")
    assert "fama_de_cazador" not in char.quests
    _dm(w, "J1", "estado")
    assert "fama_de_cazador" not in char.quests     # they said no


# --- not.: the negation the playtest needed ------------------------------

def test_not_negates_any_condition():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    assert w.condition_met(char, "not.flag.acepte_el_encargo")
    char.flags.add("acepte_el_encargo")
    assert not w.condition_met(char, "not.flag.acepte_el_encargo")
    assert w.condition_met(char, "not.not.flag.acepte_el_encargo")


def test_a_negated_typo_is_still_warned():
    c = load_content(CAMPAIGN)
    c.npcs["borin"].dialogue.steps[c.npcs["borin"].dialogue.start].options[0] \
        .conditions = ["not.flag.acepte_el_encargoo"]
    assert any("acepte_el_encargoo" in w for w in _warnings(c))


# --- neutral frequencies and the chapter news ----------------------------

def _into_the_bodega(w, node="J1"):
    char = with_char(w, node, location="plaza", hit_chance=100, attack=100)
    char.flags.add("acepte_el_encargo")
    w.admit(node, "la_bodega_del_cuervo", force=True, at="patio")
    return char


def test_adventure_rooms_ride_neutral_frequencies():
    """`patio` carried the guarida and lied. Now: aventura1/aventura2."""
    w = new_world()
    _into_the_bodega(w)
    assert w.channel_label("patio") == "aventura1"
    assert w.channel_label("bodega") == "aventura2"
    assert "canal aventura1" in _texts(_dm(w, "J1", "mirar"))


def test_the_chapter_change_is_announced_with_where_to_play():
    w = new_world()
    _into_the_bodega(w)
    replies = _ch(w, "J1", "patio", "!atacar bandido")
    news = [r for r in replies if r.kind == "channel" and "los espera" in r.text]
    assert news, "the arrival narration was broadcast"
    assert "Ahora se juega en: La guarida del Cuervo, canal aventura1" in news[0].text
    # every frequency the adventure used hears it (patio=aventura1, bodega=aventura2)
    assert {r.target for r in news} >= {"guarida", "bodega"}
    # the room itself goes where the group now stands, once, for everyone
    staged = next(r for r in news if r.target == "guarida")
    assert "La guarida del Cuervo" in staged.text and "Aquí: " in staged.text
    assert "Puedes hablar con: Tolo" in staged.text
    # ...and by DM only a pointer (2026-09-25: no longer the whole text twice)
    dms = [r for r in replies if r.kind == "dm" and r.target == "J1"]
    assert any("sigue en el canal aventura1" in r.text for r in dms)
    assert not any("los espera" in r.text for r in dms)


def test_the_radio_plan_names_frequencies_not_rooms():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from scripts.setup_channels import planned_channels
    names = [name for _, name, _ in planned_channels()]
    assert names == ["plaza", "tienda", "taberna", "aventura1", "aventura2"]


def _adventure_with(tmp_path, lines):
    from engine.loader import load_adventure
    src = (CAMPAIGN.parent / "adventures" / "cripta_del_goblin.toml").read_text()
    path = tmp_path / "a.toml"
    path.write_text(src.replace('[adventure]\n', '[adventure]\n' + lines, 1))
    return load_adventure(path, load_content(CAMPAIGN).bestiary)


@pytest.mark.parametrize("lines, match", [
    ('channel_base = "cripta"\n', "channel_base"),
    ('key_phrase = "otraClave"\n', "needs own `channels`"),
    ('channels = ["eco7"]\n', "exactly 2"),
    ('channels = ["eco7", "eco7"]\n', "repeats"),
])
def test_own_frequencies_are_checked(tmp_path, lines, match):
    from engine.errors import ContentError
    with pytest.raises(ContentError, match=match):
        _adventure_with(tmp_path, lines)


def test_an_adventure_may_name_and_key_its_own_frequencies(tmp_path):
    """Marco, 2026-09-24: generic by default, but the option stays open — a
    frequency whose name is a secret to learn (the post-apocalyptic setting)."""
    a = _adventure_with(tmp_path, 'channels = ["eco7", "bunker"]\nkey_phrase = "radioMuerta"\n')
    w = new_world()
    assert w.campaign.frequency(0, a) == "eco7"
    assert w.campaign.adventure_key(a) == "radioMuerta"
    assert w.campaign.frequency(1) == "aventura2"          # the generic stays the default
    assert w.campaign.adventure_key() == w.campaign.key_phrase


def test_an_adventures_own_frequencies_are_what_the_dm_says():
    w = new_world()
    w.adventures["la_bodega_del_cuervo"].channels = ["eco7", "bunker"]
    _into_the_bodega(w)
    assert w.channel_label("patio") == "eco7"
    assert "canal eco7" in _texts(_dm(w, "J1", "mirar"))


def test_own_frequencies_cannot_clash_with_other_radio_names():
    from engine.errors import ContentError
    from engine.loader import validate_content
    campaign, adventures, _, npcs, quests, factions = load_all()
    adventures["la_bodega_del_cuervo"].channels = ["plaza", "bunker"]
    with pytest.raises(ContentError, match="world room"):
        validate_content(campaign, adventures, npcs, quests=quests, factions=factions)
    adventures["la_bodega_del_cuervo"].channels = ["aventura1", "bunker"]
    with pytest.raises(ContentError, match="campaign"):
        validate_content(campaign, adventures, npcs, quests=quests, factions=factions)


def test_the_radio_plan_takes_an_adventures_own_frequencies(monkeypatch):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import scripts.setup_channels as setup
    real = setup.load_adventures
    def with_own(*a, **k):
        adventures = real(*a, **k)
        adventures["la_bodega_del_cuervo"].channels = ["eco7", "bunker"]
        adventures["la_bodega_del_cuervo"].key_phrase = "radioMuerta"
        return adventures
    monkeypatch.setattr(setup, "load_adventures", with_own)
    plan = setup.planned_channels("la_bodega_del_cuervo")
    assert [n for _, n, _ in plan][-2:] == ["eco7", "bunker"]
    assert plan[-1][2] != plan[0][2]                        # its own key


def test_a_bad_adventure_channel_is_refused(tmp_path):
    import pytest
    from engine.errors import ContentError
    from engine.loader import load_campaign
    src = CAMPAIGN.read_text().replace('adventure_channel = "aventura"',
                                       'adventure_channel = "Sala Grande"')
    bad = tmp_path / "c.toml"
    bad.write_text(src)
    with pytest.raises(ContentError, match="adventure_channel"):
        load_campaign(bad)


def test_every_adventure_shares_the_campaign_frequencies():
    campaign, adventures, *_ = load_all()
    w = new_world()
    for aid in adventures:
        assert [campaign.frequency(i) for i in range(2)] == ["aventura1", "aventura2"]


def test_a_quest_granted_already_half_done_names_the_real_next_goal():
    """Accepting the tutorial said «Ahora: Escucha las lecciones» and at once
    «Ahora: Ve a la tienda» — the first goal was met by the very answer."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar Mira")
    text = _texts(_dm(w, "J1", "1"))
    assert "Escucha las lecciones" not in text
    assert text.count("Ve a la tienda") == 1
    assert w.characters["J1"].quests["primeros_pasos"].objective == 1


def test_a_number_with_no_open_question_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    for reply in (_dm(w, "J1", "2"), _ch(w, "J1", "plaza", "!1")):
        assert reply[0].kind == "dm" and "ninguna pregunta abierta" in reply[0].text


# --- review fixes (2026-09-24) -------------------------------------------

def test_bang_bang_from_a_stranger_on_a_channel_is_silent():
    """No character: no public answer (airtime amplification)."""
    w = new_world()
    assert _ch(w, "X9", "plaza", "!!") == []


def test_bang_bang_is_never_an_answer_to_creation():
    w = new_world()
    _dm(w, "J1", "crear Ana")
    step = w.pending["J1"]
    stage = getattr(step, "stage", None)
    out = _dm(w, "J1", "!!")
    assert "nada que repetir" in _texts(out)
    assert getattr(w.pending["J1"], "stage", None) == stage


def test_a_frequency_cannot_reuse_a_world_room_name():
    import pytest
    from engine.errors import ContentError
    from engine.loader import validate_content
    from helpers import load_all
    campaign, adventures, _, npcs, quests, factions = load_all()
    campaign.world.locations.append("aventura1")
    with pytest.raises(ContentError, match="world room"):
        validate_content(campaign, adventures, npcs, quests=quests, factions=factions)


def test_a_chapter_with_more_rooms_than_frequencies_is_rejected(tmp_path):
    import pytest
    from engine.errors import ContentError
    from engine.loader import load_adventure, load_bestiary
    from helpers import CAMPAIGN
    bestiary = load_bestiary(CAMPAIGN.parent / "bestiary")
    src = (CAMPAIGN.parent / "adventures" / "la_bodega_del_cuervo.toml").read_text()
    src = src.replace('locations = ["guarida"]', 'locations = ["guarida", "patio", "bodega"]')
    path = tmp_path / "a.toml"
    path.write_text(src)
    with pytest.raises(ContentError, match="frequencies"):
        load_adventure(path, bestiary)


def test_provision_does_not_wait_after_its_last_attempt(monkeypatch):
    import transport.provision as prov
    sleeps = []
    monkeypatch.setattr(prov.time, "sleep", sleeps.append)
    def boom(*a, **k):
        raise OSError("gone")
    monkeypatch.setattr(prov, "_write_missing", boom)
    assert prov.provision("/dev/x", [(1, "a", b"k")], set(), log=lambda *_: None,
                          attempts=3) is False
    assert sleeps == [prov.REBOOT_WAIT] * 2


def test_the_birth_notice_says_where_you_are_once():
    """Playtest 2026-09-25: «· en Plaza del pueblo (plaza)» then «Llegas a
    Plaza del pueblo (plaza).» — the same place twice in one message."""
    w = new_world(with_origins=True)
    _dm(w, "J1", "crear Ana")
    replies = []
    for _ in range(10):
        if "J1" in w.characters:
            break
        p = w.pending["J1"]
        replies = _dm(w, "J1", "-" if p.stage == "describe" else "1")
    sheet = next(r.text for r in replies if "PV" in r.text)
    assert sheet.count("Plaza del pueblo") == 1


# --- 2026-09-25: «9) Terminar» and [fin] (Marco on the T-Deck) --------------

def test_every_conversation_offers_a_way_out_last():
    w = new_world()
    with_char(w, "J1", location="plaza")
    block = next(r for r in _dm(w, "J1", "hablar mira") if r.block)
    assert block.text.splitlines()[-1] == "9) Terminar"


def test_nine_ends_the_conversation_with_fin():
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar mira")
    out = _dm(w, "J1", "9")
    assert "J1" not in w.pending
    assert out[-1].text.endswith("[fin]")


def test_every_ending_says_fin():
    """Buying Roque's round ends the talk — and says so."""
    from helpers import pick
    w = new_world()
    with_char(w, "J1", location="taberna", gold=10)
    _dm(w, "J1", "hablar roque")
    out = pick(w, "J1", "Invitar una ronda")
    assert "J1" not in w.pending and out[-1].text == "[fin]"


def test_leaving_says_the_npcs_farewell():
    """«Solo miraba.» options are gone (9 does it); their flavour lives on
    as the NPC's `farewell` (Marco, 2026-09-25)."""
    w = new_world()
    with_char(w, "J1", location="taberna")
    _dm(w, "J1", "hablar roque")
    out = _dm(w, "J1", "9")
    assert out[-1].text == "Roque vuelve a sus jarras. [fin]"
    assert "Solo miraba" not in _texts(_dm(w, "J1", "hablar roque"))


def test_an_informative_question_returns_to_the_menu():
    """Answering «¿Alguna novedad?» to Mira ended the talk."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar mira")
    out = _dm(w, "J1", "2")
    assert w.pending["J1"].step == "saludo"
    assert not any("[fin]" in r.text for r in out)


def test_ending_a_public_scene_is_said_on_the_channel():
    from engine import story
    from engine.model import NpcPlacement
    w = new_world()
    for n in ("J1", "J2"):
        with_char(w, n, name=n, location="plaza")
        w.admit(n, "la_bodega_del_cuervo", force=True, at="patio")
    inst = w.running["la_bodega_del_cuervo"]
    story._enter_chapter(w, inst, "la_guarida")
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    _ch(w, "J1", "guarida", "!hablar borin")
    out = _ch(w, "J1", "guarida", "!9")
    assert any(r.kind == "channel" and "J1 termina la conversación" in r.text for r in out)
    assert "guarida" not in w.scene_deadlines


def test_creation_has_no_way_out_option():
    w = new_world(with_origins=True)
    out = _dm(w, "J1", "crear Ana")
    assert not any("Terminar" in r.text for r in out)


def test_a_step_is_capped_at_eight_options():
    import pytest
    from engine import loader
    from engine.errors import ContentError
    from engine.model import Interaction, InteractionOption, InteractionStep
    graph = Interaction(start="a", steps={"a": InteractionStep(
        id="a", prompt="?", options=[InteractionOption(text=str(i)) for i in range(9)])})
    with pytest.raises(ContentError, match="at most 8"):
        loader._validate_interaction(graph, "npc x")


def test_an_interrupted_tutorial_can_be_resumed():
    """Playtest 2026-09-25: walking away from Mira mid-tutorial left no way
    back to the lesson."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar mira")
    _dm(w, "J1", "1")                                   # «Soy nuevo» -> lesson step
    _dm(w, "J1", "9")                                   # walks away before listening
    block = next(r for r in _dm(w, "J1", "hablar mira") if r.block)
    assert "¿Qué me tocaba?" in block.text
    n = next(line.split(")")[0] for line in block.text.splitlines()
             if "¿Qué me tocaba?" in line)
    _dm(w, "J1", n)
    assert w.pending["J1"].step == "moverse"


def test_talking_again_to_whom_you_are_talking_to_reminds():
    """Playtest 2026-09-25: «hablar Mira» mid-talk with Mira restarted her
    greeting — walking out and back in, mid-sentence."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    _dm(w, "J1", "hablar mira")
    _dm(w, "J1", "1")                                  # into the lesson
    out = _dm(w, "J1", "hablar Mira")
    assert w.pending["J1"].step == "moverse"            # still where we were
    assert any("Sigues hablando" in r.text for r in out)
    assert not any("[fin]" in r.text for r in out)


def test_talking_to_someone_else_leaves_the_first_talk():
    w = new_world()
    with_char(w, "J1", location="taberna")
    _dm(w, "J1", "hablar roque")
    out = _dm(w, "J1", "hablar encapuchado")
    assert w.pending["J1"].source == "encapuchado"
    assert any("[fin]" in r.text for r in out)


def test_quest_news_carries_the_quest_in_braces():
    """Playtest 2026-09-25: quest progress fused into other messages was easy
    to miss — { } now mark quests, as [ ] mark system codes."""
    w = new_world()
    char = with_char(w, "J1", location="plaza", gold=20)
    _dm(w, "J1", "hablar mira")
    started = _texts(_dm(w, "J1", "1"))
    assert "{Primeros pasos} Nueva misión." in started
    _dm(w, "J1", "9")
    _dm(w, "J1", "ir tienda")
    assert "{Primeros pasos} Ahora:" in _texts(_dm(w, "J1", "comprar pocion"))
    assert _texts(_dm(w, "J1", "misiones")).startswith("{Primeros pasos}")


def test_content_using_the_engines_brackets_is_warned():
    from engine.loader import content_warnings, load_content
    c = load_content(CAMPAIGN)
    c.npcs["borin"].dialogue.steps["mostrador"].prompt = "«[Cerrado]»"
    w = content_warnings(c.campaign, c.adventures, c.npcs, c.origins, c.quests, c.factions)
    assert any("engine's signals" in x and "mostrador" in x for x in w)


def test_a_question_that_loops_back_is_not_asked_again():
    """Playtest 2026-09-25: after each answer Mira repeated «Última lección…»."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.flags.update({"tutorial_iniciado", "tutorial_completo"})
    _dm(w, "J1", "hablar mira")
    _dm(w, "J1", "1")                                  # «Recuérdame cómo pelear»
    out = _texts(_dm(w, "J1", "1"))                    # «¿Cómo se pelea?» loops back
    assert "Última lección" not in out
    assert "9) Terminar" in out                        # the list is there to answer
    assert w.pending["J1"].step == "peligros"


def test_items_always_show_the_id_to_type():
    """Playtest 2026-09-25: the shop showed «(espada_corta)», the inventory
    and rewards did not — every place an item is shown now says it."""
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.inventory += ["pocion", "pocion", "espada_corta"]
    out = _texts(_dm(w, "J1", "inventario"))
    assert "Poción (pocion) x2" in out and "Espada corta (espada_corta)" in out


def test_a_reward_names_the_id_too():
    from engine import interaction
    from engine.model import InteractionOption
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    out = interaction.apply_block(w, "J1", char, InteractionOption(
        text="", give_items=["pocion"]))
    assert "Recibes: Poción (pocion)." in _texts(out)


def test_look_says_other_players_not_alone():
    """Playtest 2026-09-25: «Estás solo aquí» with Mira standing right there."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    out = _texts(_dm(w, "J1", "mirar"))
    assert "No hay otros jugadores aquí." in out and "Mira" in out
    with_char(w, "J2", name="Bruno", location="plaza")
    assert "Otros jugadores aquí: Bruno." in _texts(_dm(w, "J1", "mirar"))
