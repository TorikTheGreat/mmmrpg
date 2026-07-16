"""Transport contract: the message envelope and the abstract interface.

This is where DESIGN §8 draws the logic/transport boundary. The engine only
knows this; nothing about Meshtastic leaks upward.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass


@dataclass
class Message:
    """A message, incoming or outgoing.

    - `kind == "channel"`: broadcast on a channel. `channel` is the location
      (in this design a location *is* a channel, §5). `to` is None.
    - `kind == "dm"`: reliable direct message. `to` is the destination node;
      `channel` is None.
    """
    sender: str                 # origin node id
    kind: str                   # "channel" | "dm"
    channel: str | None         # location/channel id when kind == "channel"
    to: str | None              # destination node when kind == "dm"
    text: str


class Transport(ABC):
    """Minimal primitives the game logic uses (§8)."""

    @abstractmethod
    def broadcast(self, location: str, text: str) -> None:
        """Broadcast to a location's channel (1 transmission, N listeners)."""

    @abstractmethod
    def send_dm(self, node: str, text: str) -> None:
        """Send a **reliable** direct message (with ACK) to a node."""

    @abstractmethod
    def receive(self) -> Iterator[Message]:
        """Drain the messages available right now.

        Non-blocking: returns whatever has arrived (possibly nothing). The
        engine loop calls it repeatedly. Each `Message` carries origin,
        channel, and whether it came by channel or DM.
        """
