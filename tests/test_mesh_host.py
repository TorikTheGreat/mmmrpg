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
    """Only what channel_map reads: the world's static rooms, founded
    settlements, and any running adventure."""
    class _Inst:
        def __init__(self, rooms):
            self.id, self._rooms = "adv", rooms

        def locations(self):
            return self._rooms

    class _World:
        def __init__(self, rooms):
            self.locations = rooms

    class _Campaign:
        def __init__(self, rooms):
            self.world = FakeWorld._World(rooms)

    def __init__(self, world_rooms, adventure_rooms=None, founded=None):
        self.world_locations = world_rooms
        self.campaign = self._Campaign(world_rooms)
        self.founded = founded or []
        self.running = {"adv": self._Inst(adventure_rooms)} if adventure_rooms else {}
        self.last_burst = {}               # delivery remembers DM bursts here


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
    crypt = [e[3] for e in t.sent if e[:3] == ("channel", "cripta", 4)]
    assert crypt and "Goblin cae" in crypt[0] and "Victoria!" in crypt[0]   # one packet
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


# --- channel labels & blocklist config (host-side helpers) --------------

def test_refresh_labels_maps_rooms_to_provisioned_slot_names():
    from engine.mesh_host import channel_map, refresh_labels
    from helpers import enter_adventure, new_world, with_char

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
    from engine.mesh_host import refresh_labels
    from helpers import enter_adventure, new_world, with_char

    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    refresh_labels(w, {"cripta_profunda": 4})   # slot 4 is provisioned as 'aventura1'
    assert w.location_labels == {"cripta_profunda": "aventura1"}


def test_load_blocklist_reads_missing_and_bad_files_safely(tmp_path):
    from engine.mesh_host import load_blocklist

    path = tmp_path / "blocklist.json"
    assert load_blocklist(path, set()) == set()             # no file: nobody blocked

    path.write_text('["!aa", "!bb"]', encoding="utf-8")
    assert load_blocklist(path, set()) == {"!aa", "!bb"}

    path.write_text('{oops', encoding="utf-8")              # a botched edit must not
    assert load_blocklist(path, {"!aa"}) == {"!aa"}         # silently unblock anyone
