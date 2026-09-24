"""HostSession: the host loop as an embeddable object (for the cockpit).

Runs entirely over SimTransport — the same loop main() drives, no radio.
"""

from engine import gm
from engine.mesh_host import HostSession
from transport.base import Message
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
