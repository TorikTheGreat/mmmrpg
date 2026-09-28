"""The envelope of an incoming message: the engine's input contract.

The engine consumes `Message`s and produces `Reply`s (engine/reply.py); a
transport's whole job is to turn its radio's traffic into the first and to
carry out the second. The envelope lives HERE, in the engine, so the engine
imports nothing from any transport — the boundary that lets the game move to
another mesh (Meshtastic today, maybe MeshCore) by writing a new transport.
Transports import this one module from the engine, and nothing else — which
is why the packet splitter lives here too: the engine packages its replies
with it and a transport's safety net cuts over-long texts with the same one.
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


def split_text(text: str, limit: int) -> list[str]:
    """Cut a long text into pieces of at most `limit` UTF-8 bytes: at the last
    line break that fits, else the last space; mid-word only when one word
    exceeds the limit. Never inside a multi-byte character (accented Spanish
    is 2 bytes a letter). Empty pieces are dropped, so "" gives []."""
    raw = text.encode("utf-8")
    pieces: list[str] = []
    while len(raw) > limit:
        cut = limit
        while cut > 0 and (raw[cut] & 0xC0) == 0x80:      # don't split a character
            cut -= 1
        window = raw[:cut]
        best = window.rfind(b"\n")
        if best <= 0:
            best = window.rfind(b" ")
        if best > 0:
            cut = best
        pieces.append(raw[:cut].decode("utf-8").rstrip())
        raw = raw[cut:].lstrip()
    if raw:
        pieces.append(raw.decode("utf-8"))
    return [p for p in pieces if p]
