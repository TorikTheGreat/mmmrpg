"""A minimal player-client for the MMMRPG mesh, bound to one player's radio.

Personal commands go to the DM node by direct message; channel commands and
chat go on a game channel. Received DMs and channel traffic print as they
arrive (on a background thread).

    python -m transport.client /dev/ttyUSB1 !8f695fbc
      <text>               -> DM the DM node (crear, comprar, ir, estado, ...)
      /c <channel> <text>  -> send on a game channel (e.g. /c cripta !atacar goblin)
      /quit

The DM node prints its id when it starts (mesh_host); the current room's
channel is whatever the DM told you (the world's rooms: plaza, tienda, ...).
"""

import sys
import threading
import time

from .channels import (
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from .meshtastic_transport import MeshtasticTransport


def _rooms(adventure_id: str | None = None) -> dict[str, int]:
    """The room->slot map, so `/c <room>` takes real room names.

    Includes the chosen adventure's rooms as well as the world's: mapping only
    the world would leave a player standing in a crypt unable to say anything —
    `broadcast` drops an unmapped room in silence.
    """
    from pathlib import Path

    from engine.loader import load_adventures, load_bestiary, load_campaign

    content = Path(__file__).resolve().parent.parent / "content"
    campaign = load_campaign(content / "campaign.toml")
    rooms = allocate(campaign.world.locations, WORLD_CHANNELS)
    if adventure_id:
        bestiary = load_bestiary(content / "bestiary")
        adventure = load_adventures(content / "adventures", bestiary)[adventure_id]
        start = adventure.chapters[adventure.start_chapter].locations
        rooms.update(allocate(start, ADVENTURE_CHANNELS))
    return rooms


def _printer(transport: MeshtasticTransport, stop: threading.Event) -> None:
    while not stop.is_set():
        for m in transport.receive():
            tag = "DM" if m.kind == "dm" else f"chan:{m.channel}"
            print(f"\n[{tag}] {m.text}\n> ", end="", flush=True)
        time.sleep(0.4)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) not in (2, 3):
        print("usage: python -m transport.client <serial-port> <dm-node-id> [<adventure-id>]")
        return 2
    port, dm_node = argv[0], argv[1]
    adventure_id = argv[2] if len(argv) == 3 else None
    rooms = _rooms(adventure_id)
    transport = MeshtasticTransport(port, rooms, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
    print(f"rooms: {rooms}")
    print(f"player {transport.node} up on {port}; DM node {dm_node}")
    print("  <text> -> DM the DM node   |   /c <channel> <text> -> on a channel   |   /quit")

    stop = threading.Event()
    threading.Thread(target=_printer, args=(transport, stop), daemon=True).start()
    try:
        while True:
            line = input("> ").strip()
            if line in ("/quit", "/q"):
                break
            if line.startswith("/c "):
                parts = line.split(maxsplit=2)
                if len(parts) < 3:
                    print("  usage: /c <channel> <text>")
                    continue
                room = parts[1]
                if room.isdecimal():        # escape hatch: address a slot directly
                    transport.location_channels.setdefault(room, int(room))
                transport.broadcast(room, parts[2])
            elif line:
                transport.send_dm(dm_node, line)
    except EOFError:
        pass
    finally:
        stop.set()
        transport.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
