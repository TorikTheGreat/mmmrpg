"""Run the MMMRPG engine over a real Meshtastic radio (the DM node).

The engine is exactly the one from the simulator — only the transport differs.
The physical game channels are a small pool recycled per chapter: when the
story moves to a new chapter, its active locations are (re)assigned to the pool.

Sending across a chapter transition is subtle: a single command (a killing
blow, a step through a door) can produce replies for the room you just left
(combat feedback) *and* the scene-set for the room you just entered, while the
engine has already advanced `world.current_chapter`. `transition_aware_send`
handles both — see its docstring.

    python -m engine.mesh_host content/poc_adventure.toml /dev/ttyUSB0
"""

import os
import sys
import time
from pathlib import Path

from transport.channels import DM_CHANNEL, GAME_CHANNELS, SEND_GAP
from transport.meshtastic_transport import MeshtasticTransport
from transport.telemetry import Telemetry

from . import combat, dispatch, story
from .errors import ContentError
from .loader import load_campaign, load_origins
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


def chapter_channels(world: WorldState) -> dict[str, int]:
    """Assign the current chapter's active locations to the physical channel pool."""
    active = world.active_locations()
    if len(active) > len(GAME_CHANNELS):
        dropped = active[len(GAME_CHANNELS):]
        print(f"WARNING: chapter has {len(active)} active locations but only "
              f"{len(GAME_CHANNELS)} channels; {dropped} get no channel and their "
              f"traffic will be dropped", file=sys.stderr)
    return {loc: GAME_CHANNELS[i] for i, loc in enumerate(active) if i < len(GAME_CHANNELS)}


def transition_aware_send(transport, replies, world, prev_chapter, on_send=None):
    """Send `replies`, correctly even when the command that produced them jumped
    chapters.

    By the time we get here the engine has already relocated the party and
    advanced `world.current_chapter`, but `replies` still targets the *old*
    chapter's locations (e.g. the killing blow's `Goblin cae` / `¡Victoria!` on
    the crypt channel) as well as the new chapter's scene-set. If we remapped
    the pool to the new chapter before sending, every old-location broadcast
    would resolve to no channel and be silently dropped.

    So on a transition we send under the **union** of the old and new channel
    maps (both resolve — and the recycled pool means they often share the same
    physical slot anyway), then settle the transport on the new map so incoming
    traffic routes to the new chapter. Returns the current chapter, to be
    threaded back in as `prev_chapter` on the next call.
    """
    if world.current_chapter != prev_chapter:
        old_map = dict(transport.location_channels)
        new_map = chapter_channels(world)
        transport.set_channels({**old_map, **new_map})   # old feedback + new scene-set both land
        _emit(transport, replies, on_send)
        transport.set_channels(new_map)                  # settle: receive routes to the new chapter
        print(f"-> chapter {world.current_chapter}: channels {new_map}")
    else:
        _emit(transport, replies, on_send)
    return world.current_chapter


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
    try:
        campaign = load_campaign(campaign_path)
        origins = load_origins(campaign_path.parent / "origins")
    except ContentError as e:
        print(f"content error: {e}")
        return 1

    world = WorldState.new(campaign, origins, world_seed=0)
    telemetry = Telemetry(TELEMETRY_PATH)
    transport = MeshtasticTransport(port, chapter_channels(world), dm_channel=DM_CHANNEL,
                                    send_gap=SEND_GAP, debug=DEBUG, telemetry=telemetry)
    chapter = world.current_chapter
    telemetry.log("session_start", detail=f"node={transport.node} chapter={chapter}")
    print(f"DM node {transport.node} up on {port}  (debug={DEBUG}, telemetry={TELEMETRY_PATH.name})")
    print(f"chapter {chapter}: channels {transport.location_channels}")

    log_send = (lambda r: print(f"-> {r.kind}->{r.target} {r.text!r}", flush=True)) if DEBUG else None

    def send_and_track(replies) -> None:
        nonlocal chapter
        prev = chapter
        chapter = transition_aware_send(transport, replies, world, chapter, on_send=log_send)
        if chapter != prev:
            telemetry.log("chapter", detail=chapter)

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
