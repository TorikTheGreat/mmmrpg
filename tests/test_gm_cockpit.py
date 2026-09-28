"""The cockpit: the pure dashboard renderer, plus one headless smoke run.

UI behavior beyond this (modals, keybindings) is exercised by hand — the
load-bearing logic (session, gm ops) already has its own tests; what these
pin is that the app boots, pumps the simulated session, and shows the world.
"""

import asyncio

from mmmrpg.engine.message import Message
from mmmrpg.host.session import HostSession
from mmmrpg.transport.sim import SimTransport
from mmmrpg.engine import vocab
from mmmrpg.ui import gm_cockpit
from mmmrpg.ui.gm_cockpit import GmCockpit, gm_actions, status_panel_lines

from helpers import CAMPAIGN, new_world, with_char


def test_status_panel_lines_show_the_glanceable_world():
    w = new_world()
    with_char(w, "J1", name="Ana", location="plaza")
    w.characters["J1"].sneaking = True
    text = status_panel_lines(w)
    assert "Ana" in text and "plaza" in text and "oculto" in text
    assert vocab.UI_PANEL_FIGHTS in text
    assert vocab.UI_PANEL_SETTLEMENTS.format(founded="—") in text


def test_the_gm_forms_offer_this_campaigns_own_examples():
    """No demo ids baked into the cockpit: examples come from the world."""
    w = new_world()
    fields = {key: example for _, form, _ in gm_actions(w)
              for key, _, example in form if example}
    assert fields["room"] in w.campaign.world.locations
    assert fields["raid"] == w.campaign.raids[0].id
    assert fields["item"] in w.campaign.item_ids()


def test_the_cockpit_boots_pumps_and_quits(tmp_path, monkeypatch):
    monkeypatch.setattr(gm_cockpit, "POLL", 0.02)     # pump fast: the test waits on it
    session = HostSession.boot(CAMPAIGN, transport=SimTransport(),
                               save_path=tmp_path / "s.json")
    session.transport.inject(Message("J1", "dm", None, "DM", "crear Ana"))
    app = GmCockpit(session, sim=True)

    async def drive():
        async with app.run_test() as pilot:
            for _ in range(200):            # a pump cycle or a few; 4 s at most
                await asyncio.sleep(0.02)
                if "J1" in session.world.pending:
                    break
            await pilot.press("q")

    asyncio.run(drive())
    assert "J1" in session.world.pending    # the worker pumped the message
