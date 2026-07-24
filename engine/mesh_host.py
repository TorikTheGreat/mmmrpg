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

import json
import os
import sys
import time
from pathlib import Path

from transport.channels import (
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, WORLD_CHANNELS, allocate,
)
from transport.meshtastic_transport import MeshtasticTransport
from transport.telemetry import Telemetry

from . import combat, dispatch, raids, story
from .errors import ContentError, SaveError
from .loader import (
    content_warnings, load_adventures, load_bestiary, load_campaign, load_factions,
    load_npcs, load_origins, load_quests, validate_content,
)
from .state import WorldState
from .store import JsonStore, restore, snapshot

ROOT = Path(__file__).resolve().parent.parent
TELEMETRY_PATH = ROOT / "telemetry.csv"   # one CSV row per rx/tx/ack/chapter, for later analysis
SAVES_DIR = ROOT / "saves"                # one save per campaign id, gitignored
BLOCKLIST_PATH = ROOT / "blocklist.json"  # JSON array of node ids; deployment config, not state
POLL_SECONDS = 1.0
REPLY_DELAY = float(os.environ.get("MESH_REPLY_DELAY", "3.0"))
# Wait this long after receiving a player's message before answering, so their radio has left its
# transmit/ACK window (LoRa half-duplex). Telemetry: a reply landing in a free window is ACKed in
# ~3s; one landing in a busy window takes ~30s and often MAX_RETRANSMITs, then costs a resend — so a
# slightly longer wait is counter-intuitively FASTER end to end. The best value is environment-
# dependent (mesh size, hops, distance): tunable via MESH_REPLY_DELAY, the seed of `calibrar`.
DEBUG = os.environ.get("MESH_DEBUG") == "1"   # log every message/reply (for playtests)
TELEMETRY_ON = os.environ.get("MESH_TELEMETRY") != "0"
# Telemetry is ON unless explicitly disabled: "we forgot to enable logging
# during the playtest" loses irreplaceable field data, while an unwanted CSV
# costs a few MB. Opt out (bench noise, disk-poor nodes) with MESH_TELEMETRY=0.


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


def refresh_labels(world: WorldState, channels: dict[str, int]) -> None:
    """Tell the engine which radio-channel name carries each live room.

    The players' radios keep the channel names they were provisioned with
    (`setup_channels.py` writes room names: the world's rooms, and the start
    chapter's rooms for the adventure) even as chapter transitions put other
    rooms on those slots. So the label for a room is the *provisioned* name of
    the slot it currently rides — that is the name the stock app shows, and
    what a player needs to know to type `!atacar` in the right place.
    """
    provisioned = {slot: room
                   for room, slot in allocate(world.world_locations, WORLD_CHANNELS).items()}
    for inst in world.running.values():
        start_rooms = inst.adventure.chapters[inst.adventure.start_chapter].locations
        provisioned.update(
            {slot: room for room, slot in allocate(start_rooms, ADVENTURE_CHANNELS).items()})
    world.location_labels = {room: provisioned[slot]
                             for room, slot in channels.items() if slot in provisioned}


def load_blocklist(path: Path, previous: set[str]) -> set[str]:
    """Read the blocklist (a JSON array of node ids), tolerating a missing file.

    On a malformed file the *previous* list is kept: during a playtest, a
    botched edit must not silently unblock a spammer.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except (OSError, json.JSONDecodeError) as e:
        print(f"WARNING: cannot read {path.name} ({e}); keeping previous blocklist",
              file=sys.stderr)
        return previous
    if not isinstance(data, list) or not all(isinstance(n, str) for n in data):
        print(f"WARNING: {path.name} must be a JSON array of node ids; "
              f"keeping previous blocklist", file=sys.stderr)
        return previous
    return set(data)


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
    """Run the DM node. The boot sequence is ordered on purpose: load and
    validate content, restore (or start) the world, read the blocklist
    (stat-before-read), bring up the radio, THEN re-announce any interrupted
    combat turn — and only then enter the receive loop, where every state
    change is saved to disk before it is transmitted."""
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
        npcs = load_npcs(content / "npcs")
        quests = load_quests(content / "quests")
        factions = load_factions(content / "factions")
        validate_content(campaign, adventures, npcs, origins, quests, factions)
    except ContentError as e:
        print(f"content error: {e}")
        return 1
    for warning in content_warnings(campaign, adventures, npcs, origins, quests, factions):
        print(f"WARNING: {warning}", file=sys.stderr)

    store = JsonStore(SAVES_DIR / f"{campaign.id}.json")
    saved = store.load()
    try:
        if saved is not None:
            world = restore(saved, campaign, origins, adventures, bestiary, npcs, quests, factions)
            print(f"restored save {store.path.name}: {len(world.characters)} characters, "
                  f"{len(world.running)} adventures running")
        else:
            world = WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                                   npcs=npcs, quests=quests, factions=factions, world_seed=0)
    except SaveError as e:
        print(f"save error: {e}\n(fix or remove {store.path} and relaunch)")
        return 1

    # Stat before reading: if the file changes while we boot (serial init and
    # the rearm transmissions take seconds), the stale mtime forces a reload on
    # the first loop pass — the harmless direction of that race.
    blocklist_mtime = _mtime(BLOCKLIST_PATH)
    world.blocked = load_blocklist(BLOCKLIST_PATH, set())
    telemetry = Telemetry(TELEMETRY_PATH) if TELEMETRY_ON else None
    channels = channel_map(world)
    refresh_labels(world, channels)
    transport = MeshtasticTransport(port, channels, dm_channel=DM_CHANNEL,
                                    send_gap=SEND_GAP, debug=DEBUG, telemetry=telemetry)
    if telemetry:
        telemetry.log("session_start", detail=f"node={transport.node} world={world.world_locations}")
    print(f"DM node {transport.node} up on {port}  (debug={DEBUG}, "
          f"telemetry={TELEMETRY_PATH.name if telemetry else 'OFF'})")
    print(f"world: {channels}  |  adventures available: {sorted(adventures)}  "
          f"|  save: {store.path.name}  |  blocked: {len(world.blocked)}")

    log_send = (lambda r: print(f"-> {r.kind}->{r.target} {r.text!r}", flush=True)) if DEBUG else None

    def send_and_track(replies) -> None:
        nonlocal channels
        prev = channels
        channels = transition_aware_send(transport, replies, world, channels, on_send=log_send)
        if channels != prev:
            refresh_labels(world, channels)
            if telemetry:
                telemetry.log("channels", detail=str(channels))

    # Interrupted turns restart at the full limit, re-announced — a node crash
    # must never cost a player their turn (see combat.rearm).
    send_and_track(combat.rearm(world, time.monotonic()))
    raids.rearm(world, time.monotonic())

    try:
        while True:
            now = time.monotonic()
            mtime = _mtime(BLOCKLIST_PATH)
            if mtime != blocklist_mtime:       # hot-reload: blocking mid-playtest must not
                blocklist_mtime = mtime        # need a restart (and lose every combat's turn)
                world.blocked = load_blocklist(BLOCKLIST_PATH, world.blocked)
                print(f"blocklist reloaded: {len(world.blocked)} nodes")
            # Save BEFORE transmitting, and before the reply/gap sleeps: once a
            # reply is on the air the players saw it happen, and a power cut
            # (§7: a field node dies without warning) must not rewind what they
            # watched — disk stays ahead of the radio, never behind.
            for msg in transport.receive():
                if DEBUG:
                    print(f"<- {msg.kind} from {msg.sender} ch={msg.channel} {msg.text!r}", flush=True)
                replies = dispatch.handle_message(world, msg, now)   # may jump chapters
                if replies:
                    # Every state-mutating path replies; chat, blocked and
                    # ignored messages return [] untouched — so this gate skips
                    # the fsync for them (SD wear; and a blocked spammer must
                    # not cost us a disk write per message). The rare mutation
                    # with no replies is caught by the shutdown save.
                    store.save(snapshot(world))
                    time.sleep(REPLY_DELAY)   # let the sender's radio free up before we answer
                send_and_track(replies)
            timed = (combat.tick(world, now) + raids.tick(world, now)
                     + dispatch.aftermath(world))   # expiry/raids/defeat/quests
            if timed:
                store.save(snapshot(world))
            send_and_track(timed)
            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        print("\nbye")
    finally:
        store.save(snapshot(world))
        if telemetry:
            telemetry.log("session_end")
            telemetry.close()
        transport.close()
    return 0


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
