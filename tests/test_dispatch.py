"""Routing a message: medium and presence rules, help, errors answered where
they were asked, movement, the blocklist, and the transport pump."""

from mmmrpg.engine.dispatch import handle_message
from mmmrpg.engine.state import new_character
from helpers import ch, dm, enter_adventure, new_world, with_char
from mmmrpg.engine.message import Message
from mmmrpg.engine import dispatch
from mmmrpg.transport.sim import SimTransport


def _world_with_char(node="J1", location="plaza"):
    """A character in the world, or inside the adventure if `location` is one of its rooms."""
    w = new_world()
    in_world = location in w.world_locations
    c = with_char(w, node, location=location if in_world else "plaza")
    if not in_world:
        enter_adventure(w, node, at=location)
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
    w = new_world()
    replies = handle_message(w, _msg("J9", "dm", None, "estado"))
    assert len(replies) == 1 and "crear" in replies[0].text.lower()


def test_help_lists_command_names():
    w = new_world()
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
    for d in ("tienda", "taberna"):
        assert d in dests
    assert "plaza" not in dests                       # can't go to where you already are


def test_help_ir_without_character_omits_destinations():
    w = new_world()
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


def test_walking_into_a_fight_joins_it():
    # entering a room where a fight is under way puts you in the turn order, so you
    # are targetable and get a turn without having to attack first
    w, _ = _world_with_char("J1", location="cripta")
    handle_message(w, _msg("J1", "channel", "cripta", "!atacar goblin"))
    w2 = with_char(w, "J2", name="Borin", location="plaza")
    enter_adventure(w, "J2", at="cripta")
    handle_message(w, _msg("J2", "dm", None, "mirar"))       # merely present, has not attacked
    combat_state = w.combats["cripta"]
    assert "J2" not in combat_state.order                    # not yet: they were placed, not moved in
    from mmmrpg.engine import combat as combat_mod
    combat_mod.join_if_fighting(w, "J2", w2)
    assert "J2" in combat_state.order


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
    w = new_world()            # J9 has no character
    replies = handle_message(w, _msg("J9", "channel", "plaza", "!mirar"))
    assert replies == []                                   # no unsolicited DM


# --- onboarding takes priority over route enforcement ------------------

def test_create_on_channel_without_character_replies_on_channel():
    w = new_world()
    replies = handle_message(w, _msg("J9", "channel", "plaza", "!crear Grognak"))
    # guidance goes on the channel — never an unsolicited DM to a bystander
    assert replies and replies[0].kind == "channel" and "privado" in replies[0].text.lower()


def test_channel_verb_by_dm_without_character_prompts_create():
    w = new_world()
    replies = handle_message(w, _msg("J9", "dm", None, "atacar goblin"))
    assert replies and "crear" in replies[0].text.lower()   # onboarding, not medium advice


# --- blocklist: a blocked node simply does not exist to the engine -----

def test_blocked_node_is_ignored_on_both_media():
    w, _ = _world_with_char()
    w.blocked.add("J1")
    assert handle_message(w, _msg("J1", "channel", "plaza", "!mirar")) == []
    assert handle_message(w, _msg("J1", "dm", None, "estado")) == []


def test_blocked_node_cannot_even_start_creating():
    """The gate sits before every flow — silence, and no state change: a reply
    would hand a spammer an airtime amplifier."""
    w = new_world()
    w.blocked.add("J9")
    assert handle_message(w, _msg("J9", "dm", None, "crear Malo")) == []
    assert "J9" not in w.pending


def test_blocking_one_node_leaves_the_rest_playing():
    w, _ = _world_with_char()
    w.blocked.add("J9")
    replies = handle_message(w, _msg("J1", "dm", None, "estado"))
    assert replies and replies[0].kind == "dm"


# --- channel labels: the DM says which channel carries a room ----------

def test_room_references_carry_their_channel_label():
    w, _ = _world_with_char()
    w.location_labels = {"plaza": "plaza"}
    replies = handle_message(w, _msg("J1", "dm", None, "mirar"))
    assert any("(plaza)" in r.text for r in replies)


def test_go_options_name_the_channel_when_it_differs_from_the_room():
    # A recycled slot: the room rides a channel still named after the room it
    # was provisioned for, so the destination says which channel to open.
    w, _ = _world_with_char()
    w.location_labels = {"tienda": "entrada"}
    replies = handle_message(w, _msg("J1", "dm", None, "ayuda ir"))
    assert any("canal entrada" in r.text for r in replies)


def test_without_labels_rooms_read_as_before():
    w, _ = _world_with_char()
    replies = handle_message(w, _msg("J1", "dm", None, "mirar"))
    assert not any("(plaza)" in r.text for r in replies)   # sim/tests: no host, no labels


def test_a_number_with_no_open_question_says_so():
    w = new_world()
    with_char(w, "J1", location="plaza")
    for reply in (dm(w, "J1", "2"), ch(w, "J1", "plaza", "!1")):
        assert reply[0].kind == "dm" and "ninguna pregunta abierta" in reply[0].text


def test_pump_answers_what_the_transport_heard():
    w = new_world()
    t = SimTransport()
    t.inject(Message("J1", "dm", None, "DM", "ayuda"))
    dispatch.pump(w, t)
    assert any(m.to == "J1" for m in t.outbox)


def test_the_help_list_fits_one_packet_with_every_command():
    from mmmrpg.engine import render
    from mmmrpg.engine.delivery import HEADER_RESERVE, PACKET_BUDGET
    listed = render.help_list()
    assert "vender" in listed
    assert len(listed.encode("utf-8")) <= PACKET_BUDGET - HEADER_RESERVE


def test_selling_is_said_by_dm():
    w, _ = _world_with_char(location="tienda")
    replies = handle_message(w, _msg("J1", "channel", "tienda", "!vender espada"))
    assert "privado" in replies[0].text.lower() or "directo" in replies[0].text.lower()
