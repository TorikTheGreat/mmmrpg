#!/usr/bin/env python3
"""Provision the MMMRPG game channels on a Meshtastic radio.

Writes the game channels as private secondary channels at the **exact slots**
the runtime addresses (mmm-a..d -> indices 2..5; see `transport.channels`), so
every radio agrees on the mapping. It never touches channel 0 (LongFast /
primary) and refuses to clobber a foreign channel it finds in a game slot. It
is idempotent (a slot already holding the right name+PSK is left alone), and
because writes can be dropped by a serial glitch it verifies the PSK — not just
the name — and retries.

The name+PSK set is persisted to `mesh_channels.json` so every radio (and a
phone, via the shared channels) gets the SAME keys. This also doubles as a
field bootstrap tool: connect a player's radio by USB and run it.

    python scripts/setup_channels.py /dev/ttyUSB0
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
from pathlib import Path

from meshtastic.protobuf import channel_pb2
from meshtastic.serial_interface import SerialInterface

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from transport.channels import GAME, GAME_CHANNEL_NAMES   # noqa: E402

CONFIG = ROOT / "mesh_channels.json"
SECONDARY = channel_pb2.Channel.Role.SECONDARY


def load_or_make_channels() -> list[tuple[str, bytes]]:
    """The shared game-channel set (name, 32-byte psk), created once and reused."""
    if CONFIG.exists():
        data = json.loads(CONFIG.read_text())
        return [(c["name"], base64.b64decode(c["psk"])) for c in data]
    channels = [(name, os.urandom(32)) for name in GAME_CHANNEL_NAMES]
    CONFIG.write_text(json.dumps(
        [{"name": n, "psk": base64.b64encode(p).decode()} for n, p in channels], indent=2))
    print(f"generated {len(channels)} game channels -> {CONFIG.name}")
    return channels


def _is_correct(ch, name: str, psk: bytes) -> bool:
    """A slot is correct only if it is our secondary with the right name AND PSK."""
    return (ch.role == SECONDARY and ch.settings.name == name
            and bytes(ch.settings.psk) == psk)


def _correct_names(node, channels: list[tuple[str, bytes]]) -> set[str]:
    """Game channels that are fully provisioned at their designated slot."""
    return {name for name, psk in channels if _is_correct(node.channels[GAME[name]], name, psk)}


def _write_missing(port: str, channels: list[tuple[str, bytes]]) -> None:
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        for name, psk in channels:
            idx = GAME[name]
            ch = node.channels[idx]
            if _is_correct(ch, name, psk):
                continue                               # already right — idempotent
            if ch.role == SECONDARY and ch.settings.name and not ch.settings.name.startswith("mmm-"):
                print(f"  refusing to overwrite foreign channel {ch.settings.name!r} at idx {idx}")
                continue                               # fail loud rather than clobber someone's channel
            ch.role = SECONDARY
            ch.settings.name = name
            ch.settings.psk = psk
            node.writeChannel(idx)
            time.sleep(0.5)                            # let the radio apply it
            print(f"  wrote {name!r} at idx {idx}")
    finally:
        iface.close()


def _verify(port: str, channels: list[tuple[str, bytes]]) -> set[str]:
    iface = SerialInterface(devPath=port)
    try:
        return _correct_names(iface.localNode, channels)
    finally:
        iface.close()


def main(port: str) -> int:
    channels = load_or_make_channels()
    wanted = {name for name, _ in channels}
    present: set[str] = set()
    for attempt in range(1, 4):
        _write_missing(port, channels)
        present = _verify(port, channels)
        if wanted <= present:
            print(f"OK: all {len(wanted)} game channels present (name+PSK) on {port} "
                  f"(channel 0 / LongFast untouched)")
            return 0
        print(f"attempt {attempt}: still missing/wrong {sorted(wanted - present)} — retrying")
    print(f"FAILED on {port}: correct {sorted(present)}, missing/wrong {sorted(wanted - present)}")
    return 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python scripts/setup_channels.py <serial-port>")
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
