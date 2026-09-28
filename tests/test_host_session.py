"""HostSession: the host loop as an embeddable object (for the cockpit).

Runs entirely over SimTransport — the same loop main() drives, no radio.
"""

from engine import gm
from host.session import HostSession
from engine.message import Message
from transport.sim import SimTransport

from helpers import CAMPAIGN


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
    import host.session as host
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
    import host.session as host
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
    import host.session as host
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
    import host.session as host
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
    import host.session as host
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
    import host.session as host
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
    import host.session as host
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
    from host.radio import Backoff
    b = Backoff(first=5, cap=12)
    assert b.ready(0)
    assert [b.failed(0), b.failed(0), b.failed(0)] == [5, 10, 12]
    assert not b.ready(11) and b.ready(12)
    b.reset()
    assert b.ready(0) and b.failed(0) == 5
