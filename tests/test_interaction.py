"""The generic interaction engine (Hito 10): NPC dialogue, conditions and
effects, and the diegetic entry — prologue included. The milestone bar: a
game enters an adventure ONLY through its hook; no `unirse` command exists.
"""

from engine import commands
from engine.dispatch import handle_message
from engine.state import PendingDialogue
from helpers import new_world, with_char
from transport.base import Message


def _dm(w, node, text, now=0.0):
    return handle_message(w, Message(node, "dm", None, "DM", text), now)


def _texts(replies):
    return "\n".join(r.text for r in replies)


def _world_at_tavern(node="J1", **stats):
    w = new_world()
    with_char(w, node, location="taberna", **stats)
    return w


# --- talking to an NPC --------------------------------------------------

def test_talk_opens_the_dialogue_with_numbered_options():
    w = _world_at_tavern()
    replies = _dm(w, "J1", "hablar tabernero")
    assert isinstance(w.pending["J1"], PendingDialogue)
    assert "Roque" in _texts(replies) and "1)" in _texts(replies)


def test_talk_to_nobody_or_from_elsewhere_fails():
    w = _world_at_tavern()
    assert "nadie" in _texts(_dm(w, "J1", "hablar fantasma"))
    w.characters["J1"].location = "plaza"
    assert "nadie" in _texts(_dm(w, "J1", "hablar tabernero"))   # Roque stands in the tavern


def test_conditioned_option_is_hidden_until_earned():
    w = _world_at_tavern()
    without = _texts(_dm(w, "J1", "hablar tabernero"))
    assert "espada" not in without.lower()          # the brag needs the sword

    w2 = _world_at_tavern()
    w2.characters["J1"].inventory.append("espada_corta")
    with_sword = _texts(_dm(w2, "J1", "hablar tabernero"))
    assert "espada" in with_sword.lower()
    # ...and the numbering maps onto what was SHOWN: picking it works.
    replies = _dm(w2, "J1", "2")
    assert "respetuoso" in _texts(replies)


def test_choice_applies_flags_and_walks_on():
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    replies = _dm(w, "J1", "1")                     # ask for rumors
    assert "vio_el_robo" in w.characters["J1"].flags
    assert "1)" in _texts(replies)                  # next step prompts again


def test_walking_away_ends_the_conversation():
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    replies = _dm(w, "J1", "ir plaza")
    assert "J1" not in w.pending
    assert "conversación" in _texts(replies).lower()


def test_a_dialogue_survives_a_restart():
    import json

    from engine.store import restore, snapshot

    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    w2 = restore(json.loads(json.dumps(snapshot(w))), w.campaign, w.origins,
                 w.adventures, w.bestiary, w.npcs)
    replies = _dm(w2, "J1", "1")                    # answered after the restart
    assert "vio_el_robo" in w2.characters["J1"].flags
    assert "1)" in _texts(replies)


# --- the milestone bar: entry happens ONLY through the hook -------------

def test_there_is_no_join_command():
    assert "unirse" not in __import__("engine.vocab_es", fromlist=["KEYWORDS"]).KEYWORDS
    assert "join" not in commands.VERBS


def test_the_hook_cannot_be_bypassed():
    w = _world_at_tavern()
    assert w.admit("J1", "cripta_del_goblin") is None      # no flag, no entry
    # reaching the prologue offer without the flag (the sword path) locks too
    w.characters["J1"].inventory.append("espada_corta")
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "2")                                      # brag: no flag raised
    replies = _dm(w, "J1", "1")                            # chase the thief anyway
    assert "no ves cómo entrar" in _texts(replies).lower()
    assert w.characters["J1"].adventure == ""


def test_the_full_diegetic_entry_choosing_the_sneaky_door():
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")                       # rumors -> flag raised
    replies = _dm(w, "J1", "1")             # chase the thief -> prologue prompt
    assert "ladrón" in _texts(replies).lower() or "grieta" in _texts(replies).lower()

    replies = _dm(w, "J1", "2")             # squeeze through the crack
    char = w.characters["J1"]
    assert char.adventure == "cripta_del_goblin"
    assert char.location == "tunel"         # the prologue chose the door...
    entry = w.running["cripta_del_goblin"].roster["J1"]
    assert entry.door == "tunel" and entry.home == "taberna"
    assert "pocion" in char.inventory       # ...and its little edge came along
    assert any(r.kind == "channel" and r.target == "tunel" for r in replies)


def test_the_frontal_door_places_in_the_crypt():
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")                       # straight through the crypt mouth
    assert w.characters["J1"].location == "cripta"
    assert w.running["cripta_del_goblin"].roster["J1"].door == "cripta"


def test_no_free_slot_stops_the_prologue_before_it_starts():
    w = _world_at_tavern()
    w.max_running = 0
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")
    replies = _dm(w, "J1", "1")             # chase the thief
    assert "más tarde" in _texts(replies).lower()
    assert "J1" not in w.pending            # not led into a prologue that can't open


# --- review regressions -------------------------------------------------

def test_readmission_keeps_the_original_home():
    """Content may run a member through another door; their way home must not
    become an adventure room (it would strand them — and poison the save)."""
    w = _world_at_tavern()
    w.characters["J1"].flags.add("vio_el_robo")
    w.admit("J1", "cripta_del_goblin", at="cripta")
    w.admit("J1", "cripta_del_goblin", at="tunel")      # a second door, mid-adventure
    entry = w.running["cripta_del_goblin"].roster["J1"]
    assert entry.home == "taberna" and entry.door == "tunel"


def test_a_member_of_another_adventure_is_refused():
    w = _world_at_tavern()
    w.characters["J1"].flags.add("vio_el_robo")
    w.characters["J1"].adventure = "otra_empresa"       # already inside something else
    assert w.admit("J1", "cripta_del_goblin") is None


def test_a_shut_door_grants_nothing_and_a_retry_grants_once():
    """The slot can fill between the prologue's prompt and the answer; a failed
    entry must not hand out the option's items (retrying would double them)."""
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")                       # prologue prompt (slot was free)
    w.max_running = 0                       # ...and now it isn't
    replies = _dm(w, "J1", "2")             # squeeze through the crack
    assert "más tarde" in _texts(replies).lower()
    assert "pocion" not in w.characters["J1"].inventory
    assert w.characters["J1"].adventure == ""

    w.max_running = 1                       # the slot frees; the retry works...
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")
    _dm(w, "J1", "2")
    assert w.characters["J1"].inventory.count("pocion") == 1   # ...and grants exactly once


def test_a_silent_plain_ending_still_says_goodbye():
    """On LoRa, silence reads as a lost message; an ending must always answer."""
    w = _world_at_tavern()
    step = w.npcs["tabernero"].dialogue.steps["saludo"]
    nada = next(o for o in step.options if o.text.startswith("Solo miraba"))
    nada.lore = ""                          # a content author forgot the goodbye line
    _dm(w, "J1", "hablar tabernero")
    shown = w.pending["J1"].shown           # answer by its visible number, however
    number = shown.index(step.options.index(nada)) + 1   # many options sit before it
    replies = _dm(w, "J1", str(number))
    assert replies and "no hay más que decir" in _texts(replies).lower()


def test_a_lethal_effect_ends_the_talk_and_never_admits_the_corpse():
    w = _world_at_tavern()
    ronda = w.npcs["tabernero"].dialogue.steps["saludo"].options[2]
    ronda.effects = {"max_hp": "-999"}      # the house pours something lethal
    _dm(w, "J1", "hablar tabernero")
    replies = _dm(w, "J1", "2")             # buy the round
    assert not w.characters["J1"].alive
    assert "muerto" in _texts(replies).lower()
    assert "J1" not in w.pending


def test_an_origin_cannot_admit_into_an_adventure():
    from pathlib import Path

    import pytest

    from engine.errors import ContentError
    from engine.loader import load_origin

    fixture = Path(__file__).resolve().parent / "fixtures" / "origin_with_enter.toml"
    with pytest.raises(ContentError, match="spawn"):
        load_origin(fixture)


def test_a_chaining_option_cannot_carry_rewards():
    from pathlib import Path

    import pytest

    from engine.errors import ContentError
    from engine.loader import load_npc

    fixture = Path(__file__).resolve().parent / "fixtures" / "npc_chain_grant.toml"
    with pytest.raises(ContentError, match="prologue"):
        load_npc(fixture)


def test_no_side_door_out_of_a_fight():
    """A placing ending mid-combat is refused (same rule as `ir`): otherwise a
    re-door would leave the member in the old room's turn order forever."""
    from engine import interaction

    w = _world_at_tavern()
    w.characters["J1"].flags.add("vio_el_robo")
    w.admit("J1", "cripta_del_goblin", at="cripta")
    handle_message(w, Message("J1", "channel", "cripta", None, "!atacar goblin"), 0.0)
    char = w.characters["J1"]
    replies = interaction.start_prologue(w, "J1", char, "cripta_del_goblin")
    assert "combate" in _texts(replies).lower()
    assert "J1" not in w.pending


def test_a_channel_verb_by_dm_does_not_destroy_the_dialogue():
    """The walk-out hatch only fires for commands that will actually run; a
    channel-only verb typed by DM would just be refused, and losing the whole
    prologue walk for it helps no one."""
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    replies = _dm(w, "J1", "atacar goblin")             # channel-only verb, by DM
    assert "J1" in w.pending                            # the conversation survives
    assert "número" in _texts(replies).lower()          # treated as a (bad) answer


def test_the_conversation_ends_when_the_npc_is_gone():
    """Chapter transitions and send_home can relocate characters into a room
    sharing the old room's id; the invariant is the NPC's actual presence."""
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    w.campaign.npcs.clear()                             # Roque is no longer placed here
    replies = _dm(w, "J1", "1")
    assert "J1" not in w.pending
    assert "conversación" in _texts(replies).lower()


def test_entry_announces_the_departure_too():
    w = _world_at_tavern()
    _dm(w, "J1", "hablar tabernero")
    _dm(w, "J1", "1")
    _dm(w, "J1", "1")
    replies = _dm(w, "J1", "2")                         # enter via the crack
    assert any(r.kind == "channel" and r.target == "taberna" and "marcha" in r.text
               for r in replies)                        # the tavern sees them leave


def test_an_at_outside_the_start_chapter_is_rejected():
    from engine.errors import ContentError
    from engine.loader import validate_content
    from helpers import load_all

    import pytest

    campaign, adventures, _, npcs, quests, factions = load_all()
    adventures["cripta_del_goblin"].chapters["descenso"].locations.remove("tunel")
    with pytest.raises(ContentError, match="tunel"):
        validate_content(campaign, adventures, npcs, quests=quests, factions=factions)


def test_an_origin_option_cannot_have_conditions():
    from pathlib import Path

    import pytest

    from engine.errors import ContentError
    from engine.loader import load_origin

    fixture = Path(__file__).resolve().parent / "fixtures" / "origin_with_conditions.toml"
    with pytest.raises(ContentError, match="conditions"):
        load_origin(fixture)
