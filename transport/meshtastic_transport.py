"""Real Meshtastic transport over a serial-connected radio.

Implements the same `Transport` contract as the simulator, so the engine runs
**unchanged** over real RF.

Safety and channels:
  - **Broadcasts never use channel index 0** (the public LongFast / default
    primary): they go only on private secondary channels (index >= 1), and any
    index-0 traffic is ignored on receive. `channelIndex` is always passed
    explicitly (its library default is 0).
  - **DMs are addressed to a node and PKC-encrypted** (nodes carry public
    keys), so they never appear as chat on any channel and need no channel
    index — only the destination node. On receive we accept an addressed
    message only if it is PKC-encrypted or arrived on a game channel; a
    plaintext direct message on channel 0 (LongFast) is ignored, so an outsider
    on the public channel can never drive the game.
  - Locations map to a small pool of physical secondary channels, recycled per
    chapter via `set_channels` (the current chapter's active locations get the
    physical slots).
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Iterator

from meshtastic.serial_interface import SerialInterface
from pubsub import pub

from .base import Message, Transport

PRIMARY_CHANNEL = 0        # LongFast / default — NEVER used for game broadcasts
BROADCAST_NUM = 0xFFFFFFFF  # Meshtastic broadcast address (a packet "to" everyone)


def node_id(num: int) -> str:
    """Meshtastic node number -> the engine's opaque string node id."""
    return f"!{num & 0xFFFFFFFF:08x}"


class MeshtasticTransport(Transport):
    def __init__(self, port: str, location_channels: dict[str, int], dm_channel: int,
                 send_gap: float = 0.0) -> None:
        if dm_channel == PRIMARY_CHANNEL:
            raise ValueError("refusing to send DMs on channel 0 (LongFast)")
        self.dm_channel = dm_channel
        self.send_gap = send_gap        # min seconds between our transmissions (airtime courtesy)
        self._last_send = 0.0
        self._inbox: deque[Message] = deque()
        self._lock = threading.Lock()   # guards the channel map: written on the main thread,
        #                                 read by _on_receive on the meshtastic reader thread
        self.set_channels(location_channels)
        self._iface = SerialInterface(devPath=port)
        self._my_num = self._iface.myInfo.my_node_num
        self.node = node_id(self._my_num)
        pub.subscribe(self._on_receive, "meshtastic.receive")

    def _throttle(self) -> None:
        """Space out our transmissions by at least `send_gap` seconds, so we
        never hammer the shared LoRa airtime (ours or other meshers')."""
        if not self.send_gap:
            return
        wait = self._last_send + self.send_gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_send = time.monotonic()

    def set_channels(self, location_channels: dict[str, int]) -> None:
        """Update the location->channel mapping. Physical secondary channels are
        recycled across chapters, so this is called on each chapter transition."""
        if PRIMARY_CHANNEL in location_channels.values():
            raise ValueError("refusing to broadcast game traffic on channel 0 (LongFast)")
        with self._lock:
            self.location_channels = location_channels
            self.channel_locations = {idx: loc for loc, idx in location_channels.items()}

    # --- Transport contract --------------------------------------------
    def broadcast(self, location: str, text: str) -> None:
        idx = self.location_channels.get(location)
        if idx is None:
            return                     # location has no channel now — drop, never fall back to 0
        self._throttle()
        self._iface.sendText(text, channelIndex=idx)

    def send_dm(self, node: str, text: str) -> None:
        # Addressed to the node and encrypted with a shared game channel's key,
        # so it decrypts without a prior PKC key exchange. It rides a game
        # channel (never 0/LongFast); other nodes ignore it because it is
        # addressed, not a broadcast. wantAck=True makes the firmware retransmit
        # until the recipient ACKs (link-layer ARQ) — the reliability the
        # Transport contract promises. (Application-level resend on top is left
        # to the caller; the RF test runner does it.)
        self._throttle()
        self._iface.sendText(text, destinationId=node, channelIndex=self.dm_channel, wantAck=True)

    def receive(self) -> Iterator[Message]:
        while self._inbox:
            yield self._inbox.popleft()

    # --- incoming ------------------------------------------------------
    def _on_receive(self, packet, interface) -> None:
        if interface is not self._iface:
            return                     # pubsub is global; only handle our own radio
        decoded = packet.get("decoded")
        if not decoded or decoded.get("portnum") != "TEXT_MESSAGE_APP":
            return                     # only text messages are game traffic
        text = decoded.get("text")
        if text is None:
            try:
                text = decoded["payload"].decode("utf-8")
            except (KeyError, UnicodeDecodeError):
                return
        frm = packet.get("from")
        if frm is None:
            return                     # malformed packet (common on lossy LoRa) — ignore
        sender = node_id(frm)

        to = packet.get("to")
        if to == self._my_num:
            # A DM to us. Accept it only if it is PKC-encrypted or arrived on a
            # game channel; a plaintext direct message on channel 0 (LongFast)
            # is public-mesh traffic, never a game command.
            channel = packet.get("channel", 0)
            pki = packet.get("pkiEncrypted") or packet.get("pki_encrypted")
            if channel == PRIMARY_CHANNEL and not pki:
                return
            self._inbox.append(Message(sender, "dm", None, self.node, text))
            return
        if to != BROADCAST_NUM:
            return                     # a DM addressed to someone else — not ours

        channel = packet.get("channel", 0)
        if channel == PRIMARY_CHANNEL:
            return                     # ignore LongFast broadcast chatter
        with self._lock:
            location = self.channel_locations.get(channel)
        if location is not None:
            self._inbox.append(Message(sender, "channel", location, None, text))

    def close(self) -> None:
        self._iface.close()
