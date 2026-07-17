"""A minimal player-client for the MMMRPG mesh, bound to one player's radio.

Personal commands go to the DM node by direct message; channel commands and
chat go on a game channel. Received DMs and channel traffic print as they
arrive (on a background thread).

    python -m transport.client /dev/ttyUSB1 !8f695fbc
      <text>               -> DM the DM node (crear, comprar, ir, estado, ...)
      /c <channel> <text>  -> send on a game channel (e.g. /c mmm-a !atacar goblin)
      /quit

The DM node prints its id when it starts (mesh_host); the current room's
channel is whatever the DM told you (bench mapping: mmm-a..d).
"""

import sys
import threading
import time

from .channels import DM_CHANNEL, GAME, SEND_GAP
from .meshtastic_transport import MeshtasticTransport


def _printer(transport: MeshtasticTransport, stop: threading.Event) -> None:
    while not stop.is_set():
        for m in transport.receive():
            tag = "DM" if m.kind == "dm" else f"chan:{m.channel}"
            print(f"\n[{tag}] {m.text}\n> ", end="", flush=True)
        time.sleep(0.4)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: python -m transport.client <serial-port> <dm-node-id>")
        return 2
    port, dm_node = argv
    transport = MeshtasticTransport(port, GAME, dm_channel=DM_CHANNEL, send_gap=SEND_GAP)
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
                transport.broadcast(parts[1], parts[2])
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
