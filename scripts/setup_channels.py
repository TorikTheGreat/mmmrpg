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

The air settings — region, modem preset, frequency slot and (only if the
organizer set it) power — come from `radio.toml`, and are written after the
channels. `--qr` builds the same thing as ONE link/QR a player scans with
the Meshtastic app instead: channels and air settings together.

    python scripts/setup_channels.py /dev/ttyUSB0
    python scripts/setup_channels.py /dev/ttyUSB0 --adventure <id>   # own frequencies
    python scripts/setup_channels.py --qr [join.png]             # the join link / QR
    python scripts/setup_channels.py --psk "criptaDelGoblin"     # just print a key
"""

from __future__ import annotations

import argparse
import base64
import sys
from pathlib import Path

from meshtastic.protobuf import channel_pb2

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.errors import ContentError                                    # noqa: E402
from engine.loader import load_adventures, load_bestiary, load_campaign    # noqa: E402
from transport.provision import provision, tune                           # noqa: E402
from transport.radio_config import join_url, load_radio_config           # noqa: E402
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
    """Provision one radio: plan from content, write what differs, verify;
    then tune its air settings from `radio.toml`.

    Writing channel settings over serial is flaky (the node reboots slots,
    acks lag), so the loop is write -> verify -> retry up to three times and
    only trusts what `_verify` reads back — never what we think we wrote."""
    try:
        plan = planned_channels(adventure_id)
        radio = load_radio_config()
    except (ContentError, ValueError) as e:
        print(f"config error: {e}")
        return 1

    print("planned layout:")
    for slot, name, psk in plan:
        print(f"  slot {slot}: {name!r}  psk={base64.b64encode(psk).decode()}")

    ours = our_room_names()
    if not provision(port, plan, ours):
        print(f"FAILED on {port}: see the attempts above")
        return 1
    print(f"OK: all {len(plan)} channels present (name+PSK) on {port} "
          f"(channel 0 / LongFast untouched)")
    if radio is None:
        print("no radio.toml: region, slot and power left as they are")
        return 0
    power = f"{radio.tx_power} dBm" if radio.tx_power is not None else "untouched"
    print(f"air: region {radio.region}, {radio.preset}, slot {radio.slot}, power {power}")
    if not tune(port, radio):
        print(f"FAILED to tune {port}: see the attempts above")
        return 1
    print("OK: air settings match radio.toml")
    return 0


def make_join_qr(out: str | None, adventure_id: str | None = None) -> int:
    """Print the one link that tunes a blank radio for the game, and save it
    as a QR image if asked (needs the `qrcode` package)."""
    try:
        radio = load_radio_config()
        if radio is None:
            raise ValueError("radio.toml is missing: the link needs region and slot")
        url = join_url(planned_channels(adventure_id), radio)
    except (ContentError, ValueError) as e:
        print(f"config error: {e}")
        return 1
    print(url)
    if out:
        try:
            import qrcode
        except ImportError:
            print("to save the QR image: pip install 'qrcode[pil]'")
            return 1
        qrcode.make(url, box_size=8, border=4).save(out)
        print(f"QR saved to {out}")
    if radio.tx_power is None:
        print("(power not included: each radio keeps its own)")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Provision a player's radio for the game.")
    ap.add_argument("port", nargs="?", help="serial port of the radio, e.g. /dev/ttyUSB0")
    ap.add_argument("--adventure", help="an adventure with its own frequencies")
    ap.add_argument("--qr", nargs="?", const="", metavar="IMAGE.png",
                    help="print the one-QR join link (and save it as an image)")
    ap.add_argument("--psk", metavar="PHRASE",
                    help="just print the readable key for a phrase (no radio)")
    args = ap.parse_args()
    # `--psk "<phrase>"` needs no radio: it prints the readable key for a
    # public-by-design channel, ready to publish and type by hand.
    if args.psk is not None:
        print(readable_psk(args.psk))
        raise SystemExit(0)
    if args.qr is not None:
        raise SystemExit(make_join_qr(args.qr or None, args.adventure))
    if not args.port:
        ap.error("a serial port is needed (or --qr / --psk)")
    raise SystemExit(main(args.port, args.adventure))
