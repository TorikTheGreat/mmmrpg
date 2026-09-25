"""The outbound-message value the dispatcher and guided flows produce."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Reply:
    """An outbound message the engine wants the transport to send.

    `block` marks text that must never be split across packets — a dialogue's
    option list: the player sees every option or none, never decides on half a
    list. `packed` marks text already packaged for the air (a `repetir`
    resend), which delivery passes through untouched."""
    kind: str      # "channel" | "dm"
    target: str    # channel (location) for "channel", node id for "dm"
    text: str
    block: bool = False
    packed: bool = False
