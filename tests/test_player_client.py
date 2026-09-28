"""The player client, headless: two sim tabs play through the app itself."""

import asyncio

from mmmrpg.ui import player_client
from mmmrpg.ui.player_client import Pane, PlayerClient
from mmmrpg.ui.links import DM_FEED, SimHub

from helpers import CAMPAIGN


def test_two_sim_players_talk_through_the_app(tmp_path, monkeypatch):
    monkeypatch.setattr(player_client, "POLL", 0.02)   # pump fast: the test waits on it
    hub = SimHub(CAMPAIGN, save_path=tmp_path / "s.json")
    panes = [Pane(hub.link("J1")), Pane(hub.link("J2"))]
    app = PlayerClient(panes, hub)

    def both_arrived():
        feed = panes[0].feeds[DM_FEED]
        return (any("Ana" in line for line in feed)          # engine answered
                and any("hola J1" in line for line in feed))  # p2p arrived

    async def drive():
        async with app.run_test(size=(120, 40)) as pilot:
            await asyncio.sleep(0.05)
            panes[0].link.dm_engine("crear Ana")       # J1 speaks to the engine
            panes[1].link.dm_player("J1", "hola J1")   # J2 whispers J1
            for _ in range(200):                       # a pump cycle or a few; 4 s at most
                await asyncio.sleep(0.02)
                if both_arrived():
                    break
            await pilot.press("q")

    asyncio.run(drive())
    assert both_arrived()
    assert "J1" in hub.session.world.pending


def test_unread_badges_and_status_capture(tmp_path):
    hub = SimHub(CAMPAIGN, save_path=tmp_path / "s.json")
    pane = Pane(hub.link("J1"))
    from mmmrpg.ui.links import Feed
    pane.deliver(Feed("plaza", "DM", "Ana llega."))
    assert pane.unread["plaza"] == 1                   # DM_FEED was selected
    pane.deliver(Feed(DM_FEED, "DM",
                      "Ana — PV 20/20 · ATQ 3 · PREC 70% · SIG 20 · PCP 30 · INI 5 · Oro 15"))
    assert "PV 20/20" in pane.status_line
    hub.close()
