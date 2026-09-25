#!/usr/bin/env python3
"""Provision a Meshtastic radio with the game's channels, **by role**.

The runtime addresses channels by role: the persistent world holds
slots 1-3, a running adventure takes 4-5, and 6/7 are reserved for a settlement
and a traded secret. This script writes exactly that layout, deriving each
channel from the content:

  - **world rooms** -> slots 1..3, all sharing the campaign's readable PSK, so a
    player pastes one key and then only edits the room name to move.
  - **the adventure frequencies** -> slots 4..5, `aventura1`/`aventura2` (the
    campaign's `adventure_channel`), under the campaign key too: every
    adventure plays on them, so a radio is provisioned once for all of them.
    An adventure that names its OWN frequencies (`channels`, maybe its own
    `key_phrase`) needs `--adventure <id>` to put those in slots 4..5.

It never touches channel 0 (LongFast / primary) and refuses to clobber a foreign
channel it finds in a game slot. Writes can be dropped by a serial glitch, so it
verifies name **and** PSK, and retries.

    python scripts/setup_channels.py /dev/ttyUSB0
    python scripts/setup_channels.py /dev/ttyUSB0 --adventure <id>   # own frequencies
    python scripts/setup_channels.py --psk "criptaDelGoblin"     # just print a key
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from meshtastic.protobuf import channel_pb2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.errors import ContentError                                    # noqa: E402
from engine.loader import load_adventures, load_bestiary, load_campaign    # noqa: E402
from transport.provision import provision                                 # noqa: E402
from transport.channels import (                                          # noqa: E402
    ADVENTURE_CHANNELS, WORLD_CHANNELS, allocate, readable_psk, warn_unallocated,
)

CONTENT = ROOT / "content"
SECONDARY = channel_pb2.Channel.Role.SECONDARY


# Channel names OUR earlier provisioning wrote to these radios (PoC era and
# bench tests). Recognized as ours so re-provisioning can recycle them; a name
# not in content and not here is somebody else's channel and stays refused.
# Marco authorized recycling test_comms on 2026-07-23.
LEGACY_NAMES = {"test_comms", "mmm-a", "mmm-b", "mmm-c", "mmm-d"}


def our_room_names() -> set[str]:
    """Every channel name this project could legitimately have put in a slot.

    Slots 4-5 held per-adventure names before (room names, then `cuervo1`-style
    frequencies), so those are ours to overwrite — only a name we do not
    recognise at all is someone else's channel worth refusing.
    """
    campaign = load_campaign(CONTENT / "campaign.toml")
    names = set(campaign.world.locations) | set(LEGACY_NAMES)
    names |= {campaign.frequency(i) for i in range(len(ADVENTURE_CHANNELS))}
    bestiary = load_bestiary(CONTENT / "bestiary")
    for adventure in load_adventures(CONTENT / "adventures", bestiary).values():
        names |= set(adventure.channels)
        names |= set(adventure.locations)     # the pre-2026-09 room-named slots
        stem = adventure.id.rsplit("_", 1)[-1][:10]
        names |= {f"{stem}{i + 1}" for i in range(len(ADVENTURE_CHANNELS))}  # cuervo1…
    return names


def planned_channels(adventure_id: str | None = None) -> list[tuple[int, str, bytes]]:
    """The (slot, name, psk) the radio should hold, straight from the content."""
    campaign = load_campaign(CONTENT / "campaign.toml")
    world_key = base64.b64decode(readable_psk(campaign.key_phrase))
    warn_unallocated("the world", campaign.world.locations, WORLD_CHANNELS)
    plan = [(slot, room, world_key)
            for room, slot in allocate(campaign.world.locations, WORLD_CHANNELS).items()]

    # Neutral frequencies, never room or adventure names: the slots are
    # recycled per chapter and per adventure, and a named channel would lie.
    adventure = None
    if adventure_id:
        bestiary = load_bestiary(CONTENT / "bestiary")
        adventures = load_adventures(CONTENT / "adventures", bestiary)
        if adventure_id not in adventures:
            raise ContentError(f"unknown adventure '{adventure_id}' "
                               f"(available: {sorted(adventures)})")
        adventure = adventures[adventure_id]
    key = base64.b64decode(readable_psk(campaign.adventure_key(adventure)))
    plan += [(slot, campaign.frequency(i, adventure), key)
             for i, slot in enumerate(ADVENTURE_CHANNELS)]
    return plan


def main(port: str, adventure_id: str | None = None) -> int:
    """Provision one radio: plan from content, write what differs, verify.

    Writing channel settings over serial is flaky (the node reboots slots,
    acks lag), so the loop is write -> verify -> retry up to three times and
    only trusts what `_verify` reads back — never what we think we wrote."""
    try:
        plan = planned_channels(adventure_id)
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    print("planned layout:")
    for slot, name, psk in plan:
        print(f"  slot {slot}: {name!r}  psk={base64.b64encode(psk).decode()}")

    ours = our_room_names()
    if provision(port, plan, ours):
        print(f"OK: all {len(plan)} channels present (name+PSK) on {port} "
              f"(channel 0 / LongFast untouched)")
        return 0
    print(f"FAILED on {port}: see the attempts above")
    return 1


if __name__ == "__main__":
    args = sys.argv[1:]
    # `--psk "<phrase>"` needs no radio: it prints the readable key for a
    # public-by-design channel, ready to publish and type by hand.
    if len(args) == 2 and args[0] == "--psk":
        print(readable_psk(args[1]))
        raise SystemExit(0)
    if len(args) == 1:
        raise SystemExit(main(args[0]))
    if len(args) == 3 and args[1] == "--adventure":
        raise SystemExit(main(args[0], args[2]))
    print("usage: python scripts/setup_channels.py <serial-port> [--adventure <id>]")
    print('       python scripts/setup_channels.py --psk "<phrase>"')
    raise SystemExit(2)
