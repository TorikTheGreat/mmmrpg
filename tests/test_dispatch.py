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
    # present in plaza; attack isn't implemented yet -> a "not available" DM
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!atacar goblin"))
    assert replies and replies[0].kind == "dm"


# --- no character yet --------------------------------------------------

def test_command_without_character_prompts_create():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "estado"))
    assert len(replies) == 1 and "crear" in replies[0].text.lower()


def test_help_works_without_character():
    w = WorldState.new(load_campaign(CAMPAIGN))
    replies = handle_message(w, _msg("J9", "dm", None, "ayuda"))
    assert replies and "mirar" in replies[0].text


# --- error routing -----------------------------------------------------

def test_dm_error_answered_by_dm():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "volar"))   # unknown verb
    assert replies[0].kind == "dm" and replies[0].target == "J1"


def test_channel_error_answered_on_channel():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "channel", "plaza", "!atacar"))  # missing arg
    assert replies[0].kind == "channel" and replies[0].target == "plaza"
