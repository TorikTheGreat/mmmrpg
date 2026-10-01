"""Run the game over a real Meshtastic radio (the DM node):

    python -m mmmrpg.host content/demo/campaign.toml /dev/ttyUSB0

The engine is exactly the simulator's — only the transport differs.
"""

import sys
import time
from pathlib import Path

from mmmrpg.engine.errors import ContentError, SaveError

from .session import HostSession
from .settings import DEBUG, POLL_SECONDS, TELEMETRY_PATH, default_telemetry


def main(argv: list[str] | None = None) -> int:
    """Run the DM node. The boot sequence is ordered on purpose: load and
    validate content, restore (or start) the world, read the blocklist
    (stat-before-read), bring up the radio, THEN re-announce any interrupted
    combat turn — and only then enter the receive loop, where every state
    change is saved to disk before it is transmitted."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: python -m mmmrpg.host <campaign.toml> <serial-port>")
        return 2
    campaign_path, port = Path(argv[0]), argv[1]
    telemetry = default_telemetry()
    on_rx = ((lambda m: print(f"<- {m.kind} from {m.sender} ch={m.channel} {m.text!r}",
                              flush=True)) if DEBUG else None)
    on_tx = ((lambda r: print(f"-> {r.kind}->{r.target} {r.text!r}", flush=True))
             if DEBUG else None)
    try:
        session = HostSession.boot(campaign_path, port=port, telemetry=telemetry,
                                   on_rx=on_rx, on_tx=on_tx, on_note=print)
    except ContentError as e:
        print(f"content error: {e}")
        return 1
    except SaveError as e:
        print(f"save error: {e}\n(fix or remove the save and relaunch)")
        return 1
    world = session.world
    if world.characters or world.running:
        print(f"restored save {session.save_file.path.name}: {len(world.characters)} "
              f"characters, {len(world.running)} adventures running")
    session.log_session_start(f"world={world.world_locations}")
    print(f"DM node {session.transport.node} up on {port}  (debug={DEBUG}, "
          f"telemetry={TELEMETRY_PATH.name if telemetry else 'OFF'})")
    print(f"world: {session.channels}  |  adventures available: "
          f"{sorted(session.content.adventures)}  |  save: {session.save_file.path.name}  "
          f"|  blocked: {len(world.blocked)}")

    for warning in session.startup_warnings():
        print(f"WARNING: {warning}", file=sys.stderr)

    # Interrupted turns restart at the full limit, re-announced — a node crash
    # must never cost a player their turn (see combat.rearm).
    session.rearm(time.monotonic())
    try:
        while True:
            try:
                session.pump_once(time.monotonic())
            except Exception as e:              # noqa: BLE001 — a serial hiccup mid-send
                # must not kill the node: the next pass reconnects if needed.
                print(f"WARNING: host loop: {type(e).__name__}: {e}", file=sys.stderr)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
