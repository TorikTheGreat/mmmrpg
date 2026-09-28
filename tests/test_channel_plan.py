"""The channel plan (mmmrpg/host/channel_plan.py): which radio slot carries which
room, and the name each slot is provisioned under."""

from mmmrpg.engine.loader import load_content
from helpers import CAMPAIGN, enter_adventure, new_world, with_char
from mmmrpg.host.channel_plan import channel_map, player_layout, refresh_labels


def test_the_radio_plan_names_frequencies_not_rooms():
    names = [name for _, name, _ in player_layout(load_content(CAMPAIGN).campaign)]
    assert names == ["plaza", "tienda", "taberna", "aventura1", "aventura2"]


def test_the_radio_plan_takes_an_adventures_own_frequencies():
    c = load_content(CAMPAIGN)
    adventure = c.adventures["la_bodega_del_cuervo"]
    adventure.channels = ["eco7", "bunker"]
    adventure.key_phrase = "radioMuerta"
    plan = player_layout(c.campaign, adventure)
    assert [n for _, n, _ in plan][-2:] == ["eco7", "bunker"]
    assert plan[-1][2] != plan[0][2]                        # its own key


def test_refresh_labels_maps_rooms_to_provisioned_slot_names():
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    channels = channel_map(w)
    refresh_labels(w, channels)
    # world rooms ride slots named after themselves; adventure rooms ride the
    # adventure's neutral frequencies (Marco, playtest 2026-09-24)
    assert w.location_labels["plaza"] == "plaza"
    assert w.location_labels["cripta"] == "aventura1"
    assert w.channel_label("cripta") == "aventura1"       # the engine derives the same


def test_refresh_labels_recycled_slot_keeps_the_neutral_name():
    """A later chapter's room rides a recycled slot; its radio-side name is the
    adventure's frequency, which never lies about which room it carries."""
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    refresh_labels(w, {"cripta_profunda": 4})   # slot 4 is provisioned as 'aventura1'
    assert w.location_labels == {"cripta_profunda": "aventura1"}


def test_the_game_budget_matches_the_radio_slot_layout():
    """The engine's room budget and the radio's slot pools must agree, or
    rooms would silently go unrouted (an import-time assert until 2026-09-27:
    asserts vanish under -O)."""
    from mmmrpg.engine.model import ADVENTURE_FREQUENCIES, WORLD_ROOMS
    from mmmrpg.transport.channels import ADVENTURE_SLOTS, WORLD_SLOTS
    assert len(WORLD_SLOTS) == WORLD_ROOMS
    assert len(ADVENTURE_SLOTS) == ADVENTURE_FREQUENCIES
