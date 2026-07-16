"""The outbound-message value the dispatcher and guided flows produce."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Reply:
    """An outbound message the engine wants the transport to send."""
    kind: str      # "channel" | "dm"
    target: str    # channel (location) for "channel", node id for "dm"
    text: str
