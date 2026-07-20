"""Run the MMMRPG engine over a real Meshtastic radio (the DM node).

The engine is exactly the one from the simulator — only the transport differs.
Physical channels are spent **by role**: the persistent world holds
the world slots forever, and a running adventure takes the adventure slots,
recycled as its chapters advance.

Sending across a remap is subtle: one command (a killing blow that ends an
adventure) can produce replies for the room being left *and* for where its
members land, while the map has already changed underneath. `transition_aware_send`
handles both — see its docstring.

    python -m engine.mesh_host content/campaign.toml /dev/ttyUSB0
"""

import os
import sys
import time
from pathlib import Path

from transport.channels import (
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.meshtastic_transport import MeshtasticTransport
from transport.telemetry import Telemetry

from . import combat, dispatch, story
from .errors import ContentError
from .loader import (
    load_adventures, load_bestiary, load_campaign, load_origins, validate_content,
)
from .state import WorldState

ROOT = Path(__file__).resolve().parent.parent
TELEMETRY_PATH = ROOT / "telemetry.csv"   # one CSV row per rx/tx/ack/chapter, for later analysis
POLL_SECONDS = 1.0
REPLY_DELAY = float(os.environ.get("MESH_REPLY_DELAY", "3.0"))
# Wait this long after receiving a player's message before answering, so their radio has left its
# transmit/ACK window (LoRa half-duplex). Telemetry: a reply landing in a free window is ACKed in
# ~3s; one landing in a busy window takes ~30s and often MAX_RETRANSMITs, then costs a resend — so a
# slightly longer wait is counter-intuitively FASTER end to end. The best value is environment-
# dependent (mesh size, hops, distance): tunable via MESH_REPLY_DELAY, the seed of `calibrar`.
DEBUG = os.environ.get("MESH_DEBUG") == "1"   # log every message/reply (for playtests)


def channel_map(world: WorldState) -> dict[str, int]:
    """Map every live room onto its physical slot **by role**.

    The persistent world always holds the world slots; each running adventure
    takes the adventure slots, recycled as its chapters advance. Rooms past a
    pool are left unmapped — `broadcast` would drop their traffic silently, so
    we say so loudly instead.
    """
    mapping = allocate(world.world_locations, WORLD_CHANNELS)
    _warn_overflow("the world", world.world_locations, WORLD_CHANNELS)
    for inst in world.running.values():
        mapping.update(allocate(inst.locations(), ADVENTURE_CHANNELS))
        _warn_overflow(f"adventure '{inst.id}'", inst.locations(), ADVENTURE_CHANNELS)
    if len(world.running) > 1:
        print(f"WARNING: {len(world.running)} adventures running but only one set of "
              f"adventure channels; they are sharing slots", file=sys.stderr)
    return mapping


def _warn_overflow(what: str, rooms: list[str], pool: list[int]) -> None:
    if len(rooms) > len(pool):
        print(f"WARNING: {what} has {len(rooms)} rooms but only {len(pool)} channels; "
              f"{rooms[len(pool):]} get none and their traffic will be dropped",
              file=sys.stderr)


def transition_aware_send(transport, replies, world, prev_map, on_send=None):
    """Send `replies`, correctly even when the room map just changed underneath.

    By the time we get here the engine may have advanced an adventure or ended
    it, but `replies` still targets the rooms as they were (the killing blow's
    `Goblin cae` on the crypt channel) as well as where its members land. If we
    remapped before sending, every reply aimed at a room that no longer has a
    slot would resolve to nothing and be dropped in silence.

    So when the map changes we send under the **union** of the old and new maps
    (both resolve — and recycled slots mean they often share the same channel),
    then settle on the new map so incoming traffic routes to the new rooms.
    Returns the map now in force, to be threaded back in on the next call.
    """
    new_map = channel_map(world)
    if new_map != prev_map:
        transport.set_channels({**prev_map, **new_map})  # old feedback + new scene-set both land
        _emit(transport, replies, on_send)
        transport.set_channels(new_map)                  # settle: receive routes to the new rooms
        print(f"-> channels {new_map}")
    else:
        _emit(transport, replies, on_send)
    return new_map


def _emit(transport, replies, on_send) -> None:
    dispatch.send(transport, replies)
    if on_send:
        for r in replies:
            on_send(r)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print("usage: python -m engine.mesh_host <campaign.toml> <serial-port>")
        return 2
    campaign_path, port = Path(argv[0]), argv[1]
    content = campaign_path.parent
    try:
        campaign = load_campaign(campaign_path)
        origins = load_origins(content / "origins")
        bestiary = load_bestiary(content / "bestiary")
        adventures = load_adventures(content / "adventures", bestiary)
        validate_content(campaign, adventures)
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    world = WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                           world_seed=0)
    telemetry = Telemetry(TELEMETRY_PATH)
    channels = channel_map(world)
    transport = MeshtasticTransport(port, channels, dm_channel=DM_CHANNEL,
                                    send_gap=SEND_GAP, debug=DEBUG, telemetry=telemetry)
    telemetry.log("session_start", detail=f"node={transport.node} world={world.world_locations}")
    print(f"DM node {transport.node} up on {port}  (debug={DEBUG}, telemetry={TELEMETRY_PATH.name})")
    print(f"world: {channels}  |  adventures available: {sorted(adventures)}")

    log_send = (lambda r: print(f"-> {r.kind}->{r.target} {r.text!r}", flush=True)) if DEBUG else None

    def send_and_track(replies) -> None:
        nonlocal channels
        prev = channels
        channels = transition_aware_send(transport, replies, world, channels, on_send=log_send)
        if channels != prev:
            telemetry.log("channels", detail=str(channels))

    try:
        while True:
            now = time.monotonic()
            for msg in transport.receive():
                if DEBUG:
                    print(f"<- {msg.kind} from {msg.sender} ch={msg.channel} {msg.text!r}", flush=True)
                replies = dispatch.handle_message(world, msg, now)   # may jump chapters
                if replies:
                    time.sleep(REPLY_DELAY)   # let the sender's radio free up before we answer
                send_and_track(replies)
            timed = combat.tick(world, now) + story.advance_story(world)   # expiry/defeat
            send_and_track(timed)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        telemetry.log("session_end")
        telemetry.close()
        transport.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
