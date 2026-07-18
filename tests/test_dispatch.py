from pathlib import Path

from engine.dispatch import handle_message
from engine.loader import load_campaign
from engine.state import WorldState, new_character
from transport.base import Message

ROOT = Path(__file__).resolve().parent.parent
CAMPAIGN = ROOT / "content" / "poc_adventure.toml"


def _world_with_char(node="J1", location="plaza"):
    campaign = load_campaign(CAMPAIGN)
    w = WorldState.new(campaign)
    c = new_character("Grognak", campaign.character_start, seed=1)
    c.location = location
    w.characters[node] = c
    return w, c


def _msg(sender, kind, channel, text):
    to = "DM" if kind == "dm" else None
    return Message(sender, kind, channel, to, text)


# --- non-commands ------------------------------------------------------

def test_channel_chat_is_ignored():
    w, _ = _world_with_char()
    assert handle_message(w, _msg("J1", "channel", "plaza", "hola equipo")) == []


# --- personal commands answer by DM ------------------------------------

def test_status_replies_by_dm():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "estado"))
    assert len(replies) == 1
    assert replies[0].kind == "dm" and replies[0].target == "J1"
    assert "Grognak" in replies[0].text


def test_look_lists_others_present():
    w, _ = _world_with_char()
    other = new_character("Borin", w.campaign.character_start, seed=2)
    other.location = "plaza"
    w.characters["J2"] = other
    replies = handle_message(w, _msg("J1", "dm", None, "mirar"))
    assert "Borin" in replies[0].text


# --- presence as authorization -----------------------------------------

def test_channel_command_ignored_when_not_present():
    w, _ = _world_with_char(location="cripta")   # standing in the crypt
    # attack issued on the plaza channel, but the character isn't there
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!atacar goblin"))
    assert replies == []


def test_channel_command_passes_presence_when_present():
    w, _ = _world_with_char(location="plaza")
    # present in plaza; attack isn't implemented yet -> "not available" ON THE CHANNEL
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!atacar goblin"))
    assert replies and replies[0].kind == "channel" and replies[0].target == "plaza"


# --- no character yet --------------------------------------------------

def test_command_without_character_prompts_create():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "estado"))
    assert len(replies) == 1 and "crear" in replies[0].text.lower()


def test_help_lists_command_names():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "ayuda"))
    assert replies and "mirar" in replies[0].text and "comprar" in replies[0].text


def test_help_detail_for_a_command_shows_medium():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "ayuda mirar"))
    text = replies[0].text.lower()
    assert "mirar" in text and "directo" in text          # description + DM medium


def test_help_detail_for_unknown_command():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "ayuda volar"))
    assert "no existe" in replies[0].text.lower()


def test_help_ir_lists_current_destinations():
    w, _ = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "dm", None, "ayuda ir"))
    assert len(replies) == 2                         # usage + a second message with destinations
    dests = replies[1].text
    for d in ("tienda", "taberna", "entrada"):
        assert d in dests
    assert "plaza" not in dests                       # can't go to where you already are


def test_help_ir_without_character_omits_destinations():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "ayuda ir"))
    assert len(replies) == 1                          # just the usage; no character -> no destinations


# --- error routing -----------------------------------------------------

def test_dm_error_answered_by_dm():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "volar"))   # unknown verb
    assert replies[0].kind == "dm" and replies[0].target == "J1"


def test_channel_error_answered_on_channel():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!atacar"))  # missing arg
    assert replies[0].kind == "channel" and replies[0].target == "plaza"


# --- inventory ---------------------------------------------------------

def test_inventory_empty_by_dm():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "inventario"))
    assert replies[0].kind == "dm" and "vac" in replies[0].text.lower()


def test_inventory_lists_items():
    w, c = _world_with_char()
    c.inventory = ["espada_corta"]
    replies = handle_message(w, _msg("J1", "dm", None, "inventario"))
    assert "Espada corta" in replies[0].text   # resolved to the display name


# --- movement ----------------------------------------------------------

def test_move_changes_location_and_announces_both_channels():
    w, c = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "dm", None, "ir tienda"))
    assert c.location == "tienda"
    targets = {(r.kind, r.target) for r in replies}
    assert ("channel", "plaza") in targets    # departure, publicly
    assert ("channel", "tienda") in targets   # arrival, publicly
    assert any(r.kind == "dm" and r.target == "J1" for r in replies)   # private context


def test_move_to_inactive_location_is_rejected():
    w, c = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "dm", None, "ir dungeon"))   # not active in 'pueblo'
    assert c.location == "plaza"              # unchanged
    assert replies[0].kind == "dm"


def test_move_already_here():
    w, c = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "dm", None, "ir plaza"))
    assert c.location == "plaza"
    assert "ya estás" in replies[0].text.lower()


def test_threshold_move_descends_without_stale_arrival():
    # stepping onto 'entrada' triggers the pueblo -> dungeon jump, relocating to 'cripta'
    w, c = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "dm", None, "ir entrada"))
    assert w.current_chapter == "dungeon" and c.location == "cripta"
    # exactly one personal room description — the crypt's, not the threshold's too
    look_dms = [r for r in replies if r.kind == "dm" and r.target == "J1"]
    assert len(look_dms) == 1 and "cripta" in look_dms[0].text.lower()
    assert not any(r.target == "entrada" for r in replies)   # no stale arrival on the threshold channel


# --- route / medium enforcement ----------------------------------------

def test_channel_verb_by_dm_is_nudged_to_channel():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "atacar goblin"))  # attack is channel-only
    assert replies[0].kind == "dm" and "canal" in replies[0].text.lower()


def test_dm_verb_on_channel_by_player_is_nudged_to_dm():
    w, _ = _world_with_char(location="plaza")
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!mirar"))  # look is dm-only
    assert replies[0].kind == "dm" and "privado" in replies[0].text.lower()


def test_bystander_channel_command_gets_no_dm():
    w = WorldState.new(load_campaign(CAMPAIGN))            # J9 has no character
    replies = handle_message(w, _msg("J9", "channel", "plaza", "!mirar"))
    assert replies == []                                   # no unsolicited DM


# --- onboarding takes priority over route enforcement ------------------

def test_create_on_channel_without_character_replies_on_channel():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "channel", "plaza", "!crear Grognak"))
    # guidance goes on the channel — never an unsolicited DM to a bystander
    assert replies and replies[0].kind == "channel" and "privado" in replies[0].text.lower()


def test_channel_verb_by_dm_without_character_prompts_create():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "atacar goblin"))
    assert replies and "crear" in replies[0].text.lower()   # onboarding, not medium advice
