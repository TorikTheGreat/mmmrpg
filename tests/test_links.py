"""The client's link seam: sim tabs share one world; DMs route correctly."""

from mmmrpg.ui.links import DM_FEED, SimHub

from helpers import CAMPAIGN


def _hub(tmp_path):
    return SimHub(CAMPAIGN, save_path=tmp_path / "s.json")


def test_two_sim_tabs_share_one_world(tmp_path):
    hub = _hub(tmp_path)
    j1, j2 = hub.link("J1"), hub.link("J2")
    j1.dm_engine("crear Ana")
    hub.pump(now=1.0)
    feeds = j1.poll()
    assert any(f.where == DM_FEED and "Ana" in f.text for f in feeds)
    assert "J1" in hub.session.world.pending
    assert not any(f.where == DM_FEED for f in j2.poll())   # J2 got no private line
    hub.close()


def test_channel_talk_reaches_the_other_tab_and_the_engine(tmp_path):
    hub = _hub(tmp_path)
    j1, j2 = hub.link("J1"), hub.link("J2")
    j1.say("plaza", "hola?")
    assert any(f.where == "plaza" and f.sender == "J1" for f in j2.poll())
    hub.pump(now=1.0)      # chat: engine ignores it, but it flowed through
    hub.close()


def test_player_to_player_dm_never_touches_the_engine(tmp_path):
    hub = _hub(tmp_path)
    j1, j2 = hub.link("J1"), hub.link("J2")
    before = len(hub.session.transport.outbox)
    j1.dm_player("J2", "¿traicionamos a la milicia?")
    got = [f for f in j2.poll() if f.where == DM_FEED]
    assert got and got[0].sender == "J1" and "milicia" in got[0].text
    hub.pump(now=1.0)
    assert len(hub.session.transport.outbox) == before   # the engine never spoke
    hub.close()


def test_an_unverified_dm_address_is_announced_not_adopted_in_silence(tmp_path):
    """SerialLink learns the engine's node from the first DM — which may be
    a teammate's. It must SAY so, or every later command misroutes silently
    (and that node's lines render as 'DM': a spoofing vector)."""
    from mmmrpg.ui.links import SerialLink
    link = SerialLink.__new__(SerialLink)          # no radio: exercise poll() alone
    link.dm_node, link.learned_dm, link.rooms = "", False, {}

    class _T:
        def receive(self):
            from mmmrpg.engine.message import Message
            yield Message("!otro_jugador", "dm", None, "yo", "eh, ¿me pasás oro?")
    link.transport = _T()
    feeds = link.poll()
    assert link.dm_node == "!otro_jugador" and link.learned_dm
    assert any("adopto" in f.text for f in feeds)  # the client warned


def test_broadcasts_from_the_engine_reach_every_sim_tab(tmp_path):
    hub = _hub(tmp_path)
    j1, j2 = hub.link("J1"), hub.link("J2")
    from mmmrpg.engine import gm
    hub.session.gm_apply(gm.announce(hub.session.world, "plaza", "¡Tiembla!"))
    hub.pump(now=1.0)
    assert any("Tiembla" in f.text for f in j1.poll())
    assert any("Tiembla" in f.text for f in j2.poll())
    hub.close()
