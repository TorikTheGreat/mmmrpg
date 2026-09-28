"""Transport contract: what a radio (or the simulator) must offer the game.

A transport turns its mesh's traffic into the engine's `Message` envelope
(engine/message.py — the one engine module transports import) and carries
out sends. Nothing about Meshtastic leaks upward: porting the game to another
mesh means writing another subclass of `Transport`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from engine.message import Message


class Transport(ABC):
    """Minimal primitives the game logic uses."""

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
