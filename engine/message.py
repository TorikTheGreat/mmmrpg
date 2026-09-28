"""The envelope of an incoming message: the engine's input contract.

The engine consumes `Message`s and produces `Reply`s (engine/reply.py); a
transport's whole job is to turn its radio's traffic into the first and to
carry out the second. The envelope lives HERE, in the engine, so the engine
imports nothing from any transport — the boundary that lets the game move to
another mesh (Meshtastic today, maybe MeshCore) by writing a new transport.
Transports import this one module from the engine, and nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Message:
    """A message as the engine sees it, whatever radio carried it.

    - `kind == "channel"`: heard on a channel. `channel` is the location (in
      this game a location *is* a channel); `to` is None.
    - `kind == "dm"`: a direct message. `to` is the destination node;
      `channel` is None.
    """
    sender: str                 # origin node id
    kind: str                   # "channel" | "dm"
    channel: str | None         # location/channel id when kind == "channel"
    to: str | None              # destination node when kind == "dm"
    text: str
