#!/usr/bin/env python3
"""Provision a Meshtastic radio with the game's channels, **by role**.

The runtime addresses channels by role: the persistent world holds
slots 1-3, a running adventure takes 4-5, and 6/7 are reserved for a settlement
and a traded secret. This script writes exactly that layout, deriving each
channel from the content:

  - **world rooms** -> slots 1..3, all sharing the campaign's readable PSK, so a
    player pastes one key and then only edits the room name to move.
  - **an adventure's rooms** -> slots 4..5, under *that adventure's* own key, so
    recycling the slots doesn't let the last adventure's players listen in.

It never touches channel 0 (LongFast / primary) and refuses to clobber a foreign
channel it finds in a game slot. Writes can be dropped by a serial glitch, so it
verifies name **and** PSK, and retries.

    python scripts/setup_channels.py /dev/ttyUSB0
    python scripts/setup_channels.py /dev/ttyUSB0 --adventure cripta_del_goblin
    python scripts/setup_channels.py --psk "criptaDelGoblin"     # just print a key
"""

from __future__ import annotations

import base64
import sys
import time
from pathlib import Path

from meshtastic.protobuf import channel_pb2
from meshtastic.serial_interface import SerialInterface

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.errors import ContentError                                    # noqa: E402
from engine.loader import load_adventures, load_bestiary, load_campaign    # noqa: E402
from transport.channels import (                                          # noqa: E402
    ADVENTURE_CHANNELS, PRIMARY_CHANNEL, WORLD_CHANNELS, allocate, readable_psk,
)

CONTENT = ROOT / "content"
SECONDARY = channel_pb2.Channel.Role.SECONDARY


def _warn_dropped(what: str, rooms: list[str], pool: list[int]) -> None:
    """`allocate` drops rooms past the pool; say so instead of shipping a radio
    that is silently deaf in those rooms."""
    if len(rooms) > len(pool):
        print(f"  WARNING: {what} has {len(rooms)} rooms but only {len(pool)} slots; "
              f"{rooms[len(pool):]} will have no channel")


# Channel names OUR earlier provisioning wrote to these radios (PoC era and
# bench tests). Recognized as ours so re-provisioning can recycle them; a name
# not in content and not here is somebody else's channel and stays refused.
# Marco authorized recycling test_comms on 2026-07-23.
LEGACY_NAMES = {"test_comms", "mmm-a", "mmm-b", "mmm-c", "mmm-d"}


def our_room_names() -> set[str]:
    """Every channel name this project could legitimately have put in a slot.

    Slots 4-5 are *designed* to be recycled between adventures, so a slot holding
    the previous adventure's room is ours to overwrite — only a name we do not
    recognise at all is someone else's channel worth refusing.
    """
    campaign = load_campaign(CONTENT / "campaign.toml")
    names = set(campaign.world.locations) | set(LEGACY_NAMES)
    bestiary = load_bestiary(CONTENT / "bestiary")
    for adventure in load_adventures(CONTENT / "adventures", bestiary).values():
        names |= set(adventure.locations)
    return names


def planned_channels(adventure_id: str | None = None) -> list[tuple[int, str, bytes]]:
    """The (slot, name, psk) the radio should hold, straight from the content."""
    campaign = load_campaign(CONTENT / "campaign.toml")
    world_key = base64.b64decode(readable_psk(campaign.key_phrase))
    _warn_dropped("the world", campaign.world.locations, WORLD_CHANNELS)
    plan = [(slot, room, world_key)
            for room, slot in allocate(campaign.world.locations, WORLD_CHANNELS).items()]

    if adventure_id:
        bestiary = load_bestiary(CONTENT / "bestiary")
        adventures = load_adventures(CONTENT / "adventures", bestiary)
        if adventure_id not in adventures:
            raise ContentError(f"unknown adventure '{adventure_id}' "
                               f"(available: {sorted(adventures)})")
        adventure = adventures[adventure_id]
        key = base64.b64decode(readable_psk(adventure.key_phrase))
        rooms = adventure.chapters[adventure.start_chapter].locations
        _warn_dropped(f"adventure '{adventure_id}'", rooms, ADVENTURE_CHANNELS)
        plan += [(slot, room, key)
                 for room, slot in allocate(rooms, ADVENTURE_CHANNELS).items()]
    return plan


def _is_correct(ch, name: str, psk: bytes) -> bool:
    """A slot is correct only if it is our secondary with the right name AND PSK."""
    return (ch.role == SECONDARY and ch.settings.name == name
            and bytes(ch.settings.psk) == psk)


def _write_missing(port: str, plan: list[tuple[int, str, bytes]], ours: set[str]) -> None:
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        for slot, name, psk in plan:
            if slot == PRIMARY_CHANNEL:
                continue                                   # never touch LongFast
            ch = node.channels[slot]
            if _is_correct(ch, name, psk):
                continue                                   # already right — idempotent
            existing = ch.settings.name
            if ch.role == SECONDARY and existing and existing not in ours:
                print(f"  refusing to overwrite foreign channel {existing!r} at slot {slot}")
                continue                                   # fail loud rather than clobber
            if existing and existing != name:
                print(f"  recycling slot {slot}: {existing!r} -> {name!r}")
            ch.role = SECONDARY
            ch.settings.name = name
            ch.settings.psk = psk
            node.writeChannel(slot)
            time.sleep(0.5)                                # let the radio apply it
            print(f"  wrote {name!r} at slot {slot}")
    finally:
        iface.close()


def _verify(port: str, plan: list[tuple[int, str, bytes]]) -> set[str]:
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        return {name for slot, name, psk in plan
                if _is_correct(node.channels[slot], name, psk)}
    finally:
        iface.close()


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
    wanted = {name for _, name, _ in plan}
    present: set[str] = set()
    for attempt in range(1, 4):
        _write_missing(port, plan, ours)
        present = _verify(port, plan)
        if wanted <= present:
            print(f"OK: all {len(wanted)} channels present (name+PSK) on {port} "
                  f"(channel 0 / LongFast untouched)")
            return 0
        print(f"attempt {attempt}: still missing/wrong {sorted(wanted - present)} — retrying")
    print(f"FAILED on {port}: correct {sorted(present)}, missing/wrong {sorted(wanted - present)}")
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
