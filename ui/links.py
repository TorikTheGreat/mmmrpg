"""Player links — what a client tab talks through.

The client UI is identical whether a tab is a REAL radio or a simulated
player; this module is that seam. A link receives `Feed` events (channel
lines, DMs) and sends text (to a room, to the engine, or to another player
— the last one travels node-to-node and the engine never sees it, which is
the point: private diplomacy is structurally private).

- `SerialLink`: one Meshtastic radio on a serial port. The engine's node id
  comes from `--dm` or, failing that, is LEARNED from the first DM to
  arrive — and announced in the feed, because the first DM is not
  necessarily the engine's: a teammate (or a stranger on the mesh) who
  writes first would otherwise become "the DM" silently, swallowing every
  command afterwards. Pin it with `--dm` for a session that matters.
- `SimHub` + `SimLink`: one embedded engine world shared by every sim tab —
  prototyping with zero hardware. Broadcasts reach every sim player (a
  radio holds all the world channels; so does the hub), DMs only their
  target, and player-to-player DMs are routed hub-side without touching
  the engine, mirroring how the mesh does it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from host.session import HostSession
from host.settings import SAVES_DIR
from engine.message import Message
from transport.channels import (
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.sim import SimTransport

DM_FEED = "✉ DM"        # the engine's private line, shown as one more "channel"


@dataclass
class Feed:
    """One line for one tab: which feed it lands in, who said it, the text."""
    channel: str        # room id, or DM_FEED
    sender: str
    text: str


class SerialLink:
    """A tab riding one real radio."""

    def __init__(self, port: str, rooms: dict[str, int], *, dm_node: str = "",
                 label: str = "") -> None:
        from transport.meshtastic_transport import MeshtasticTransport
        self.transport = MeshtasticTransport(port, rooms, dm_channel=DM_CHANNEL,
                                            send_gap=SEND_GAP)
        self.node = self.transport.node
        self.label = label or port.rsplit("/", 1)[-1]
        self.rooms = rooms
        self.dm_node = dm_node          # learned from traffic if not given
        self.learned_dm = False         # True once adopted from an unverified DM

    def poll(self) -> list[Feed]:
        out: list[Feed] = []
        for m in self.transport.receive():
            if m.kind == "dm":
                if not self.dm_node:
                    # Usually the engine (it answers a fresh player first),
                    # but nothing guarantees it — so adopt the address AND
                    # say so, loudly, instead of misrouting in silence.
                    self.dm_node = m.sender
                    self.learned_dm = True
                    out.append(Feed(DM_FEED, "cliente",
                                    f"[!] adopto {m.sender} como el nodo del DM "
                                    f"(usá --dm para fijarlo si no es)"))
                who = "DM" if m.sender == self.dm_node else m.sender
                out.append(Feed(DM_FEED, who, m.text))
            else:
                out.append(Feed(m.channel, m.sender, m.text))
        return out

    def say(self, room: str, text: str) -> None:
        self.transport.broadcast(room, text)

    def dm_engine(self, text: str) -> str | None:
        if not self.dm_node:
            return ("aún no sé el nodo del DM — decláralo con --dm o espera "
                    "su primer mensaje")
        self.transport.send_dm(self.dm_node, text)
        return None

    def dm_player(self, node: str, text: str) -> None:
        self.transport.send_dm(node, text)      # PKC node-to-node; engine never sees it

    def close(self) -> None:
        self.transport.close()


class SimHub:
    """The shared engine world behind every simulated tab."""

    def __init__(self, campaign_path, save_path=None) -> None:
        self.session = HostSession.boot(
            campaign_path, transport=SimTransport(),
            save_path=save_path or SAVES_DIR / "jugador_sim.json")
        self.session.rearm(time.monotonic())   # the same clock pump() uses
        self._cursor = 0                  # outbox position already routed
        self.links: list[SimLink] = []

    def link(self, node: str) -> "SimLink":
        link = SimLink(self, node)
        self.links.append(link)
        return link

    def pump(self, now: float) -> None:
        """One engine beat, then route everything new to the sim tabs."""
        self.session.pump_once(now)
        outbox = self.session.transport.outbox
        for m in outbox[self._cursor:]:
            if m.kind == "channel":
                for link in self.links:   # every sim radio holds every channel
                    link.inbox.append(Feed(m.channel, "DM", m.text))
            else:
                for link in self.links:
                    if link.node == m.to:
                        link.inbox.append(Feed(DM_FEED, "DM", m.text))
        self._cursor = len(outbox)

    def close(self) -> None:
        self.session.close()


class SimLink:
    """A tab riding the hub — same surface as SerialLink."""

    def __init__(self, hub: SimHub, node: str) -> None:
        self.hub, self.node, self.label = hub, node, node
        self.rooms = dict.fromkeys(hub.session.world.world_locations, 0)
        self.inbox: list[Feed] = []

    def poll(self) -> list[Feed]:
        out, self.inbox = self.inbox, []
        return out

    def say(self, room: str, text: str) -> None:
        # The room hears you (other sim tabs), and the engine hears you.
        for link in self.hub.links:
            if link is not self:
                link.inbox.append(Feed(room, self.node, text))
        self.hub.session.transport.inject(Message(self.node, "channel", room, None, text))

    def dm_engine(self, text: str) -> str | None:
        self.hub.session.transport.inject(
            Message(self.node, "dm", None, self.hub.session.transport.dm_node, text))
        return None

    def dm_player(self, node: str, text: str) -> None:
        # Node-to-node, engine untouched — exactly like the mesh does it.
        for link in self.hub.links:
            if link.node == node:
                link.inbox.append(Feed(DM_FEED, self.node, text))

    def close(self) -> None:
        pass


def radio_rooms(campaign_path) -> dict[str, int]:
    """The channel->slot map a player radio was provisioned with (world rooms
    by id, plus the shared adventure frequencies `aventura1`, `aventura2`) —
    what `SerialLink` listens and shows feeds by."""
    from engine.loader import load_content
    c = load_content(campaign_path)
    rooms = allocate(c.campaign.world.locations, WORLD_CHANNELS)
    # The generic frequencies, plus any adventure's own (same slots: the
    # radio holds whichever set it was provisioned with).
    for adventure in [None, *c.adventures.values()]:
        rooms.update({c.campaign.frequency(i, adventure): slot
                      for i, slot in enumerate(ADVENTURE_CHANNELS)})
    return rooms
