"""The DM host's channel handling when the room map changes underneath a send.

Regression for the bug where remapping the physical channels *before* sending a
message's replies dropped every reply aimed at a room that no longer had a slot
— e.g. the killing blow's `Goblin cae` / `¡Victoria!` on the crypt channel
vanished the instant the adventure ended and freed its slots.
"""

from engine.mesh_host import transition_aware_send
from engine.reply import Reply


class FakeTransport:
    """Records what actually goes out; a broadcast to an unmapped location is
    dropped (idx None), exactly as MeshtasticTransport.broadcast would drop it."""

    def __init__(self, location_channels):
        self.location_channels = dict(location_channels)
        self.sent = []

    def set_channels(self, mapping):
        self.location_channels = dict(mapping)

    def broadcast(self, location, text):
        self.sent.append(("channel", location, self.location_channels.get(location), text))

    def send_dm(self, node, text):
        self.sent.append(("dm", node, None, text))


class FakeWorld:
    """Only what channel_map reads: the world's rooms and any running adventure."""
    class _Inst:
        def __init__(self, rooms):
            self.id, self._rooms = "adv", rooms

        def locations(self):
            return self._rooms

    def __init__(self, world_rooms, adventure_rooms=None):
        self.world_locations = world_rooms
        self.running = {"adv": self._Inst(adventure_rooms)} if adventure_rooms else {}


def test_ending_still_delivers_the_old_rooms_replies():
    # Killing blow: the feedback targets the crypt, but the adventure just ended
    # and freed its slots, leaving only the world's rooms mapped.
    old_map = {"plaza": 1, "cripta": 4}
    t = FakeTransport(old_map)
    w = FakeWorld(["plaza"])                       # no adventure running any more
    replies = [
        Reply("channel", "cripta", "Goblin cae"),
        Reply("channel", "cripta", "Victoria!"),
        Reply("dm", "!player", "Victoria: el goblin cae"),
    ]

    now_map = transition_aware_send(t, replies, w, old_map)

    dropped = [e for e in t.sent if e[0] == "channel" and e[2] is None]
    assert not dropped, f"old-room replies were dropped: {dropped}"
    assert ("channel", "cripta", 4, "Goblin cae") in t.sent
    assert ("channel", "cripta", 4, "Victoria!") in t.sent
    # ...and the transport settles on the new map, so future receives route right.
    assert now_map == {"plaza": 1}
    assert t.location_channels == {"plaza": 1}


def test_no_remap_sends_normally():
    world_map = {"plaza": 1}
    t = FakeTransport(world_map)
    w = FakeWorld(["plaza"])
    transition_aware_send(t, [Reply("channel", "plaza", "hola")], w, world_map)
    assert t.sent == [("channel", "plaza", 1, "hola")]


def test_starting_an_adventure_delivers_both_sides_of_the_move():
    # An adventure opens: replies still name the world rooms its members left,
    # while the new crypt room has just claimed an adventure slot.
    world_only = {"plaza": 1, "tienda": 2, "taberna": 3}
    t = FakeTransport(world_only)
    w = FakeWorld(["plaza", "tienda", "taberna"], ["cripta"])
    replies = [
        Reply("channel", "tienda", "Grognak se marcha"),
        Reply("channel", "cripta", "Asalto a la cripta"),
    ]
    transition_aware_send(t, replies, w, world_only)
    dropped = [e for e in t.sent if e[0] == "channel" and e[2] is None]
    assert not dropped, f"replies were dropped across the remap: {dropped}"
    # the world keeps its slots; the crypt took the first adventure slot
    assert t.location_channels == {"plaza": 1, "tienda": 2, "taberna": 3, "cripta": 4}
