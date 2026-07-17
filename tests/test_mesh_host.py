"""The DM host's channel handling across a chapter transition.

Regression for the bug where remapping the physical channel pool *before*
sending a message's replies dropped every reply aimed at the room the party
just left — e.g. the killing blow's `Goblin cae` / `¡Victoria!` on the crypt
channel vanished the instant the story jumped to the victory chapter.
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
    def __init__(self, chapter, active):
        self.current_chapter = chapter
        self._active = active

    def active_locations(self):
        return self._active


def test_transition_still_delivers_old_room_replies():
    # Killing blow: combat feedback targets the old room (cripta); the engine
    # has already jumped dungeon -> victoria (new active location 'refugio').
    t = FakeTransport({"cripta": 2})
    w = FakeWorld("victoria", ["refugio"])
    replies = [
        Reply("channel", "cripta", "Goblin cae"),
        Reply("channel", "cripta", "Victoria!"),
        Reply("dm", "!player", "Victoria: el goblin cae"),
    ]

    now_chapter = transition_aware_send(t, replies, w, "dungeon")

    dropped = [e for e in t.sent if e[0] == "channel" and e[2] is None]
    assert not dropped, f"old-room replies were dropped: {dropped}"
    assert ("channel", "cripta", 2, "Goblin cae") in t.sent
    assert ("channel", "cripta", 2, "Victoria!") in t.sent
    # ...and the transport settles on the new chapter, so future receives route right.
    assert now_chapter == "victoria"
    assert t.location_channels == {"refugio": 2}


def test_no_transition_sends_normally():
    t = FakeTransport({"cripta": 2})
    w = FakeWorld("dungeon", ["cripta"])
    transition_aware_send(t, [Reply("channel", "cripta", "hit")], w, "dungeon")
    assert t.sent == [("channel", "cripta", 2, "hit")]


def test_pueblo_to_dungeon_departure_notices_survive():
    # Stepping through the door: 'X se marcha' (tienda) + 'X llega' (entrada)
    # are produced under the pueblo map, but the step jumped to the dungeon.
    pueblo = {"plaza": 2, "tienda": 3, "taberna": 4, "entrada": 5}
    t = FakeTransport(pueblo)
    w = FakeWorld("dungeon", ["cripta"])
    replies = [
        Reply("channel", "tienda", "Grognak se marcha"),
        Reply("channel", "entrada", "Grognak llega"),
        Reply("channel", "cripta", "Asalto a la cripta"),
    ]
    transition_aware_send(t, replies, w, "pueblo")
    dropped = [e for e in t.sent if e[0] == "channel" and e[2] is None]
    assert not dropped, f"transition replies were dropped: {dropped}"
    assert t.location_channels == {"cripta": 2}
