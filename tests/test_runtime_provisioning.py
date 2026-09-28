"""Writing a founded settlement's channel on the DM radio mid-game
(mutmut 2026-09-24: 64 surviving mutants, no test at all).

The serial writer and the radio are faked; what is checked is the host's
side: only stale slots are written, undelivered messages survive the swap,
failures back off instead of storming the serial port, and a radio that
doesn't come back is handed to the reconnection instead of killing the game.
Also transport.provision's own retry loop.
"""

import pytest

import mmmrpg.host.live_provisioning as host
from mmmrpg.transport import provision as transport_provision
from mmmrpg.engine import settlements
from mmmrpg.host.live_provisioning import ProvisionState, provision_live_channels
from mmmrpg.engine.state import QuestProgress
from helpers import new_world, with_char
from mmmrpg.engine.message import Message
from mmmrpg.transport.channels import SETTLEMENT_SLOTS
from mmmrpg.transport.sim import SimTransport


class _Radio(SimTransport):
    def __init__(self):
        super().__init__()
        self.closed = False
        self.lost = False
        self.telemetry = None

    def close(self):
        self.closed = True


@pytest.fixture
def founded():
    w = new_world()
    char = with_char(w, "J1", location="plaza")
    char.faction = "milicia"
    char.quests["la_fundacion_del_faro"] = QuestProgress(objective=1, done=True)   # the chain
    settlements.found(w, "J1", char, "el_faro")
    return w


def _fake(monkeypatch, *, writes=True, reopen=True, raises=False):
    calls = {"provision": [], "open": 0}
    def provision(port, plan, ours, **kw):
        calls["provision"].append((plan, ours, kw))
        if raises:
            raise OSError("serial gone")
        return writes
    # Patched at its source: the host imports it only when it writes.
    monkeypatch.setattr(transport_provision, "provision", provision)
    fresh = _Radio()

    def open_radio(port, world, telemetry=None, **kw):
        calls["open"] += 1
        return fresh if reopen else None
    monkeypatch.setattr(host, "open_radio", open_radio)
    return calls, fresh


def test_nothing_to_write_touches_nothing(monkeypatch):
    w = new_world()
    calls, _ = _fake(monkeypatch)
    radio = _Radio()
    assert provision_live_channels(w, radio, "/dev/x", ProvisionState()) is radio
    assert calls["provision"] == [] and not radio.closed


def test_a_founding_is_written_and_the_inbox_survives(monkeypatch, founded):
    calls, fresh = _fake(monkeypatch)
    radio = _Radio()
    radio.inject(Message("J2", "dm", None, "DM", "estado"))
    done = ProvisionState()
    out = provision_live_channels(founded, radio, "/dev/x", done)
    assert out is fresh and radio.closed
    (plan, ours, kw), = calls["provision"]
    assert [(slot, name) for slot, name, _ in plan] == [(SETTLEMENT_SLOTS[0], "el_faro")]
    assert "el_faro" in ours and kw["attempts"] == host.LIVE_PROVISION_ATTEMPTS
    assert done.settlement_keys["el_faro"] == founded.secrets["el_faro"].psk
    assert [m.text for m in fresh.receive()] == ["estado"]
    # ...and once written, nothing more to do.
    assert provision_live_channels(founded, fresh, "/dev/x", done) is fresh
    assert len(calls["provision"]) == 1


@pytest.mark.parametrize("writes, raises", [(False, False), (True, True)])
def test_a_failed_write_backs_off(monkeypatch, founded, writes, raises):
    calls, fresh = _fake(monkeypatch, writes=writes, raises=raises)
    done = ProvisionState()
    out = provision_live_channels(founded, _Radio(), "/dev/x", done)
    assert out is fresh                                # the radio is reopened anyway
    assert "el_faro" not in done.settlement_keys
    assert done.backoff.failures == 1 and done.backoff.next_try > 0
    provision_live_channels(founded, out, "/dev/x", done)
    assert len(calls["provision"]) == 1                # not before the backoff expires


def test_a_radio_that_does_not_come_back_goes_to_reconnection(monkeypatch, founded):
    _fake(monkeypatch, reopen=False)
    radio = _Radio()
    radio.inject(Message("J2", "dm", None, "DM", "estado"))
    out = provision_live_channels(founded, radio, "/dev/x", ProvisionState())
    assert out is radio and radio.lost                 # the host's reconnect takes over
    assert [m.text for m in radio.receive()] == ["estado"]


def test_an_adventure_with_its_own_frequencies_retunes_the_dm_radio(monkeypatch):
    """Review 2026-09-24: players were told `#eco7` but the DM radio still
    held aventura1 — every command in the adventure silently lost."""
    from helpers import enter_adventure
    w = new_world()
    with_char(w, "J1", location="plaza")
    adventure = w.adventures["cripta_del_goblin"]
    adventure.channels, adventure.key_phrase = ["eco7", "bunker"], "radioMuerta"
    calls, fresh = _fake(monkeypatch)
    done = ProvisionState()
    assert provision_live_channels(w, _Radio(), "/dev/x", done) is not None
    assert calls["provision"] == []                  # generic, as setup_channels left it
    enter_adventure(w, "J1")
    radio = provision_live_channels(w, _Radio(), "/dev/x", done)
    (plan, ours, _), = calls["provision"]
    assert [(slot, name) for slot, name, _ in plan] == [(4, "eco7"), (5, "bunker")]
    assert {"aventura1", "aventura2", "eco7", "bunker"} <= ours
    provision_live_channels(w, radio, "/dev/x", done)
    assert len(calls["provision"]) == 1              # written once
    w.send_home(w.running["cripta_del_goblin"])
    provision_live_channels(w, radio, "/dev/x", done)
    plan, _, _ = calls["provision"][-1]
    assert [name for _, name, _ in plan] == ["aventura1", "aventura2"]   # back to generic


def test_a_generic_adventure_needs_no_retuning(monkeypatch):
    from helpers import enter_adventure
    w = new_world()
    with_char(w, "J1", location="plaza")
    enter_adventure(w, "J1")
    calls, _ = _fake(monkeypatch)
    provision_live_channels(w, _Radio(), "/dev/x", ProvisionState())
    assert calls["provision"] == []


def test_provision_does_not_wait_after_its_last_attempt(monkeypatch):
    import mmmrpg.transport.provision as prov
    sleeps = []
    monkeypatch.setattr(prov.time, "sleep", sleeps.append)
    def boom(*a, **k):
        raise OSError("gone")
    monkeypatch.setattr(prov, "_write_missing", boom)
    assert prov.provision("/dev/x", [(1, "a", b"k")], set(), log=lambda *_: None,
                          attempts=3) is False
    assert sleeps == [prov.REBOOT_WAIT] * 2
