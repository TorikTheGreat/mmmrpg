"""The outbound-message value every engine flow produces and
engine/delivery.py packs for the air — the output half of the engine's
contract with a transport (engine/message.py is the input half)."""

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

    def __post_init__(self) -> None:
        # Where a message goes is as much the game as what it says: a refusal
        # meant for one player must never go out on a room's channel, nor
        # vanish unaddressed. A malformed Reply is a bug — fail at its birth,
        # not in the transport (mutation testing, 2026-09-24: hundreds of
        # misrouted replies went unnoticed by tests that read only the text).
        if self.kind not in ("dm", "channel"):
            raise ValueError(f"Reply kind must be 'dm' or 'channel', got {self.kind!r}")
        if not isinstance(self.target, str) or not self.target:
            raise ValueError(f"Reply needs a target, got {self.target!r}")
        if not isinstance(self.text, str):
            raise ValueError(f"Reply text must be a string, got {self.text!r}")
