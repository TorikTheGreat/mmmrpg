"""HostSession: the host loop as an embeddable object (for the cockpit).

Runs entirely over SimTransport — the same loop main() drives, no radio:
reconnection, the DM's announcements, scene clocks, sending across a
channel remap, and the blocklist file.
"""

from mmmrpg.engine import gm
from mmmrpg.host.session import HostSession, transition_aware_send
from mmmrpg.engine.message import Message
from mmmrpg.transport.sim import SimTransport

from helpers import CAMPAIGN, ch, party_in_bodega
from mmmrpg.engine.model import NpcPlacement
from mmmrpg.engine.reply import Reply


def _session(tmp_path):
    return HostSession.boot(CAMPAIGN, transport=SimTransport(),
                            save_path=tmp_path / "s.json")


def test_a_simulated_session_plays_and_saves(tmp_path):
    s = _session(tmp_path)
    s.rearm(0.0)
    s.transport.inject(Message("J1", "dm", None, "DM", "crear Ana"))
    s.pump_once(now=1.0)
    assert "J1" in s.world.pending                       # creation started
    assert any(r.kind == "dm" and r.to == "J1" for r in s.transport.outbox)
    assert (tmp_path / "s.json").exists()                # saved before sending
    s.close()


def test_gm_apply_saves_even_a_replyless_mutation(tmp_path):
    s = _session(tmp_path)
    s.transport.inject(Message("J1", "dm", None, "DM", "crear Ana"))
    s.pump_once(now=1.0)
    mtime = (tmp_path / "s.json").read_bytes()
    s.world.flags.add("evento_del_gm")                   # mutated, no replies
    s.gm_apply([])
    assert (tmp_path / "s.json").read_bytes() != mtime   # still hit the disk
    s.close()


def test_gm_ops_flow_through_the_session(tmp_path):
    s = _session(tmp_path)
    s.gm_apply(gm.announce(s.world, "plaza", "Tiembla la tierra."))
    last = s.transport.outbox[-1]
    assert last.kind == "channel" and last.channel == "plaza"
    s.close()


class _Radio(SimTransport):
    """A simulated radio that can drop off like the T-Beam did."""
    def __init__(self):
        super().__init__()
        self.lost = False
        self.closed = False

    def close(self):
        self.closed = True


def test_a_lost_radio_is_reopened_and_its_inbox_survives(tmp_path, monkeypatch):
    """Playtest 2026-09-24: the T-Beam dropped off USB 8 s after boot and the
    host stayed up but deaf. Now it reopens by itself."""
    import mmmrpg.host.session as host
    monkeypatch.setattr(host, "REPLY_DELAY", 0)   # no airtime courtesy in a test
    old = _Radio()
    s = HostSession.boot(CAMPAIGN, transport=old, save_path=tmp_path / "s.json")
    s.port = "/dev/fake"                     # behave like a radio session
    fresh = _Radio()
    s.opener = lambda: fresh
    old.inject(Message("J1", "dm", None, "DM", "crear Ana"))   # arrived before the drop
    old.lost = True
    s.pump_once(now=1.0)
    assert old.closed and s.transport is fresh
    s.pump_once(now=2.0)                      # the salvaged message is processed
    assert "J1" in s.world.pending


def test_a_failed_reopen_keeps_the_salvaged_inbox(tmp_path, monkeypatch):
    """Review: the drained inbox was a local, lost if the first reopen failed."""
    import mmmrpg.host.session as host
    monkeypatch.setattr(host, "REPLY_DELAY", 0)
    old = _Radio()
    s = HostSession.boot(CAMPAIGN, transport=old, save_path=tmp_path / "s.json")
    s.port = "/dev/fake"
    fresh = _Radio()
    answers = [None, fresh]                  # still rebooting, then back
    s.opener = lambda: answers.pop(0)
    old.inject(Message("J1", "dm", None, "DM", "crear Ana"))
    old.lost = True
    s.pump_once(now=0.0)                      # reopen fails
    s.pump_once(now=100.0)                    # reopen works
    assert s.transport is fresh
    s.pump_once(now=101.0)
    assert "J1" in s.world.pending


def test_a_radio_that_wont_come_back_is_retried_with_backoff(tmp_path):
    old = _Radio()
    s = HostSession.boot(CAMPAIGN, transport=old, save_path=tmp_path / "s.json")
    s.port = "/dev/fake"
    tries = []
    s.opener = lambda: tries.append(1)       # returns None: still unplugged
    old.lost = True
    s.pump_once(now=0.0)
    s.pump_once(now=1.0)                      # too soon: no new attempt
    assert len(tries) == 1
    s.pump_once(now=10.0)                     # past the first wait: try again
    assert len(tries) == 2


class _Announcing(SimTransport):
    def __init__(self):
        super().__init__()
        self.announced = 0

    def announce(self):
        self.announced += 1

    newcomer = False

    def take_newcomer(self):
        seen, self.newcomer = self.newcomer, False
        return seen


def test_the_host_announces_itself_at_boot_and_periodically(tmp_path):
    """Bench 2026-09-24: radios that never heard the DM's key cannot DM it."""
    import mmmrpg.host.session as host
    t = _Announcing()
    s = HostSession.boot(CAMPAIGN, transport=t, save_path=tmp_path / "s.json")
    s.pump_once(now=0.0)
    s.pump_once(now=10.0)
    assert t.announced == 1
    s.pump_once(now=host.ANNOUNCE_EVERY + 1)
    assert t.announced == 2


def test_a_reconnected_radio_announces_again(tmp_path):
    old, fresh = _Radio(), _Radio()
    fresh.announced = 0
    fresh.announce = lambda: setattr(fresh, "announced", fresh.announced + 1)
    s = HostSession.boot(CAMPAIGN, transport=old, save_path=tmp_path / "s.json")
    s.pump_once(now=0.0)
    s.opener = lambda: fresh
    old.lost = True
    s.pump_once(now=10.0)
    assert fresh.announced == 1


def test_a_newcomer_radio_gets_an_answer_within_a_minute(tmp_path):
    import mmmrpg.host.session as host
    t = _Announcing()
    t.newcomer = False
    s = HostSession.boot(CAMPAIGN, transport=t, save_path=tmp_path / "s.json")
    s.pump_once(now=0.0)                       # boot announcement
    t.newcomer = True                          # a player's radio said hello
    s.pump_once(now=10.0)                      # too soon after the last one
    assert t.announced == 1
    s.pump_once(now=host.ANNOUNCE_MIN_GAP + 1)
    assert t.announced == 2


def test_boot_resumes_the_saved_world(tmp_path):
    """A relaunched host (the solar node rebooting) picks the game up."""
    save = tmp_path / "s.json"
    first = HostSession.boot(CAMPAIGN, transport=SimTransport(), save_path=save)
    first.transport.inject(Message("J1", "dm", None, "DM", "crear Ana"))
    first.pump_once(now=1.0)
    first.close()
    second = HostSession.boot(CAMPAIGN, transport=SimTransport(), save_path=save)
    assert "J1" in second.world.pending
    assert second.content is not None and second.content.campaign.id == second.world.campaign.id


def test_boot_without_radio_or_transport_is_refused(tmp_path):
    import pytest
    with pytest.raises(ValueError, match="port"):
        HostSession.boot(CAMPAIGN, save_path=tmp_path / "s.json")


def test_one_newcomer_one_answer(tmp_path):
    import mmmrpg.host.session as host
    t = _Announcing()
    t.newcomer = False
    s = HostSession.boot(CAMPAIGN, transport=t, save_path=tmp_path / "s.json")
    s.pump_once(now=0.0)
    t.newcomer = True
    s.pump_once(now=host.ANNOUNCE_MIN_GAP + 1)
    assert t.announced == 2
    for k in range(2, 6):                       # nobody new since: quiet
        s.pump_once(now=host.ANNOUNCE_MIN_GAP * k + 1)
    assert t.announced == 2


def test_a_failed_announcement_is_retried_soon(tmp_path):
    import mmmrpg.host.session as host
    t = _Announcing()
    fails = [True]

    def flaky():
        if fails.pop(0) if fails else False:
            raise OSError("radio busy")
        t.announced += 1
    t.announce = flaky
    s = HostSession.boot(CAMPAIGN, transport=t, save_path=tmp_path / "s.json")
    s.pump_once(now=0.0)                           # fails
    assert t.announced == 0
    s.pump_once(now=host.ANNOUNCE_MIN_GAP + 1)     # retried within a minute
    assert t.announced == 1


def test_the_operator_sees_warnings_in_the_front_end_not_on_stderr(tmp_path, monkeypatch,
                                                                    capsys):
    """The cockpit is a Textual app: whatever the host printed never reached
    the GM. Warnings go to the session's `on_note` when a front-end gave one."""
    import mmmrpg.host.session as host
    bad = tmp_path / "blocklist.json"
    bad.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(host, "BLOCKLIST_PATH", bad)
    notes = []
    HostSession.boot(CAMPAIGN, transport=SimTransport(),
                     save_path=tmp_path / "save.json", on_note=notes.append)
    assert any("blocklist" in n for n in notes)
    assert "blocklist" not in capsys.readouterr().err


def test_every_front_end_gets_the_same_startup_warnings(tmp_path):
    s = _session(tmp_path)
    s.world.restore_notes.append("dropped a stale conversation")
    warnings = s.startup_warnings()
    assert "dropped a stale conversation" in warnings
    assert warnings[:len(s.content.warnings())] == s.content.warnings()


def test_a_backoff_doubles_up_to_its_cap_and_resets():
    from mmmrpg.host.radio import Backoff
    b = Backoff(first=5, cap=12)
    assert b.ready(0)
    assert [b.failed(0), b.failed(0), b.failed(0)] == [5, 10, 12]
    assert not b.ready(11) and b.ready(12)
    b.reset()
    assert b.ready(0) and b.failed(0) == 5


# --- reconnection ------------------------------------------------------------

def test_salvaged_messages_are_delivered_once(tmp_path, monkeypatch):
    import mmmrpg.host.session as host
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


# --- scenes on the host's clock -------------------------------------------------

def test_the_host_announces_a_silent_speaker(tmp_path):
    s = HostSession.boot(CAMPAIGN, transport=SimTransport(), save_path=tmp_path / "s.json")
    w = s.world
    inst = party_in_bodega(w)
    inst.chapter().npcs.append(NpcPlacement(npc="borin", location="guarida"))
    ch(w, "J1", "guarida", "!hablar borin", 0.0)
    s.transport.outbox.clear()
    s.pump_once(now=w.campaign.turn_limit + 1)
    assert any("se queda callado" in m.text for m in s.transport.outbox)


# --- sending across a channel remap ------------------------------------------
# Regression (PoC radio run): remapping the physical channels *before* sending
# dropped every reply aimed at a room that had just lost its slot — the killing
# blow's «Goblin cae» / «¡Victoria!» vanished as the adventure ended.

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


# --- the blocklist -----------------------------------------------------------

def test_load_blocklist_reads_missing_and_bad_files_safely(tmp_path):
    from mmmrpg.host.session import load_blocklist

    path = tmp_path / "blocklist.json"
    assert load_blocklist(path, set()) == set()             # no file: nobody blocked

    path.write_text('["!aa", "!bb"]', encoding="utf-8")
    assert load_blocklist(path, set()) == {"!aa", "!bb"}

    path.write_text('{oops', encoding="utf-8")              # a botched edit must not
    assert load_blocklist(path, {"!aa"}) == {"!aa"}         # silently unblock anyone
