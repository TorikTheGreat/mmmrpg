"""Transport contract: what a radio (or the simulator) must offer the game.

A transport turns its mesh's traffic into the engine's `Message` envelope
(engine/message.py — the one engine module transports import) and carries
out sends. Nothing about Meshtastic leaks upward: porting the game to another
mesh means writing another subclass of `Transport`.

Four primitives are abstract; the rest are optional capabilities with
harmless defaults, so the host can call them on any transport instead of
probing for them — a mesh that has no such thing simply keeps the default.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from mmmrpg.engine.message import Message


class Transport(ABC):
    """The primitives the host uses to talk to the players."""

    # Set when the link underneath is gone (a USB reset, a reboot): the host
    # then closes this transport and opens a fresh one.
    lost: bool = False
    # Where the transport writes its RF event rows (a transport.telemetry
    # Telemetry), handed on to its replacement when the host reopens it.
    telemetry = None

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

    @abstractmethod
    def inject(self, msg: Message) -> None:
        """Queue a message as if it had been received: how a transport swap
        carries the old instance's undrained inbox over, and how the
        simulator (and tests) make a player speak."""

    # --- optional capabilities -----------------------------------------
    def set_channels(self, location_channels: dict[str, int]) -> None:
        """Adopt the live room -> slot map; called whenever it changes."""

    def announce(self) -> None:
        """Introduce the DM node on the mesh so players' radios can reach
        it. Default: nothing to say (the simulator needs no introduction)."""

    def take_newcomer(self) -> bool:
        """Whether a new radio introduced itself since the last call (the
        host then answers with `announce` soon). Default: never."""
        return False

    def lora_config(self):
        """The radio's LoRa settings, for the host to compare against
        `radio.toml`. Default: None — no radio, nothing to compare."""
        return None

    def close(self) -> None:
        """Release the link. Default: nothing to release."""
