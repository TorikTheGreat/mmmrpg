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
    ADVENTURE_CHANNELS, DM_CHANNEL, SEND_GAP, SETTLEMENT_SLOTS, WORLD_CHANNELS,
    allocate, warn_unallocated,
)
from transport.meshtastic_transport import MeshtasticTransport
from transport.telemetry import Telemetry

from . import combat, dispatch, raids, story
from .errors import ContentError, SaveError
from .loader import (
    load_content,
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


# One live world per process; the cache avoids re-deriving the slot map (and
# re-printing its warnings) every second at idle. Keyed by id(world) so a
# restore mid-session can't serve a stale map.
_MAP_CACHE: dict[int, tuple] = {}


def channel_map(world: WorldState) -> dict[str, int]:
    """Map every live room onto its physical slot **by role**.

    The persistent world always holds the world slots; each running adventure
    takes the adventure slots, recycled as its chapters advance. Rooms past a
    pool are left unmapped — `broadcast` would drop their traffic silently, so
    we say so loudly instead.
    """
    key = _map_key(world)
    cached = _MAP_CACHE.get(id(world))
    if cached is not None and cached[0] == key:
        return dict(cached[1])
    static_rooms = list(world.campaign.world.locations)
    mapping = allocate(static_rooms, WORLD_CHANNELS)
    warn_unallocated("the world", static_rooms, WORLD_CHANNELS)
    # Founded settlements ride their own slot pool, in founding order — never
    # the world pool (they would silently displace static rooms).
    mapping.update(allocate(list(world.founded), SETTLEMENT_SLOTS))
    warn_unallocated("founded settlements", list(world.founded), SETTLEMENT_SLOTS)
    for inst in world.running.values():
        mapping.update(allocate(inst.locations(), ADVENTURE_CHANNELS))
        warn_unallocated(f"adventure '{inst.id}'", inst.locations(), ADVENTURE_CHANNELS)
    if len(world.running) > 1:
        print(f"WARNING: {len(world.running)} adventures running but only one set of "
              f"adventure channels; they are sharing slots", file=sys.stderr)
    _MAP_CACHE[id(world)] = (key, dict(mapping))
    return mapping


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
                   for room, slot in allocate(list(world.campaign.world.locations),
                                              WORLD_CHANNELS).items()}
    provisioned.update({slot: room
                        for room, slot in allocate(list(world.founded),
                                                   SETTLEMENT_SLOTS).items()})
    for inst in world.running.values():
        start_rooms = inst.adventure.chapters[inst.adventure.start_chapter].locations
        provisioned.update(
            {slot: room for room, slot in allocate(start_rooms, ADVENTURE_CHANNELS).items()})
    world.location_labels = {room: provisioned[slot]
                             for room, slot in channels.items() if slot in provisioned}


def settlement_channel_plan(world: WorldState) -> list[tuple[int, str, str]]:
    """(slot, channel-name, psk-base64) the DM radio must hold so founded
    settlements' rooms actually route.

    Channel name = settlement id (rooms are provisioned by id everywhere) and
    the key is the settlement's minted secret — so the room's traffic is only
    hearable by keyholders, which is the entire point of earning it. Pure and
    testable; the serial writing lives in transport.provision."""
    plan = []
    slots = allocate(list(world.founded), SETTLEMENT_SLOTS)
    for sid, slot in slots.items():
        state = world.secrets.get(sid)
        if state and state.psk:
            plan.append((slot, sid, state.psk))
    return plan


def provision_settlements(world: WorldState, transport, port: str,
                          provisioned: dict) -> object:
    """Bring the DM radio up to date with the founded settlements.

    `provisioned` maps settlement id -> the psk we last wrote (mutated here);
    a founding or a rotation makes it stale. Channel writes can reboot the
    radio, so the live transport is closed, the slots are written on a fresh
    connection, and a new transport is returned (the caller swaps it in). The
    game pauses a few seconds exactly at the founding — narratable, and rare.
    """
    import base64

    from transport.provision import provision

    plan = settlement_channel_plan(world)
    stale = [(slot, name, psk) for slot, name, psk in plan
             if provisioned.get(name) != psk]
    now = time.monotonic()
    if not stale or now < provisioned.get("__next_try__", 0.0):
        return transport
    print(f"provisioning settlement channels: {[name for _, name, _ in stale]}")
    # Undrained messages must survive the swap: the reader thread kept
    # accepting while we slept and sent, and a founding is exactly when
    # players are typing.
    pending_msgs = list(transport.receive())
    transport.close()
    try:
        raw_plan = [(slot, name, base64.b64decode(psk)) for slot, name, psk in stale]
        ours = set(world.campaign.settlements) | {name for _, name, _ in raw_plan}
        if provision(port, raw_plan, ours):
            for _, name, psk in stale:
                provisioned[name] = psk
            provisioned.pop("__failures__", None)
            provisioned.pop("__next_try__", None)
        else:
            _provision_backoff(provisioned, now)
    except Exception as e:                      # noqa: BLE001 — a radio mid-reboot
        # throws serial errors; the game must outlive its own provisioning.
        print(f"WARNING: settlement provisioning error: {e}", file=sys.stderr)
        _provision_backoff(provisioned, now)
    # The reopen sits in the same danger window (the radio may still be
    # rebooting from the writes) — retry briefly rather than die holding
    # everyone's undelivered messages.
    fresh = None
    for attempt in range(5):
        try:
            fresh = MeshtasticTransport(port, channel_map(world), dm_channel=DM_CHANNEL,
                                        send_gap=SEND_GAP, debug=DEBUG,
                                        telemetry=transport.telemetry)
            break
        except Exception as e:                  # noqa: BLE001
            print(f"WARNING: radio not back yet ({e}); retrying", file=sys.stderr)
            time.sleep(3)
    if fresh is None:
        raise RuntimeError(f"the radio on {port} did not come back after "
                           f"provisioning — check the hardware and relaunch")
    for msg in pending_msgs:
        fresh.inject(msg)
    return fresh


def _provision_backoff(provisioned: dict[str, str], now: float) -> None:
    """Exponential backoff for a failing provision — a foreign channel in the
    slot (which `provision` rightly refuses to clobber) would otherwise turn
    the main loop into a serial close/reopen storm."""
    failures = int(provisioned.get("__failures__", 0)) + 1
    provisioned["__failures__"] = failures
    provisioned["__next_try__"] = now + min(600.0, 30.0 * (2 ** failures))  # float, not a psk
    print(f"WARNING: settlement provisioning failed ({failures}x); next try in "
          f"{min(600, 30 * 2 ** failures)}s", file=sys.stderr)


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


def _map_key(world: WorldState) -> tuple:
    """What the channel map is a pure function of: the founded settlements
    and each running adventure's active rooms."""
    return (tuple(world.founded),
            tuple(sorted((aid, tuple(inst.locations()))
                         for aid, inst in world.running.items())))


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
        content_bundle = load_content(campaign_path)
    except ContentError as e:
        print(f"content error: {e}")
        return 1
    campaign, origins = content_bundle.campaign, content_bundle.origins
    for warning in content_bundle.warnings():
        print(f"WARNING: {warning}", file=sys.stderr)

    store = JsonStore(SAVES_DIR / f"{campaign.id}.json")
    saved = store.load()
    try:
        if saved is not None:
            world = restore(saved, campaign, origins, **content_bundle.world_kwargs())
            print(f"restored save {store.path.name}: {len(world.characters)} characters, "
                  f"{len(world.running)} adventures running")
        else:
            world = WorldState.new(campaign, origins, **content_bundle.world_kwargs(),
                                   world_seed=0)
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
    provisioned: dict = {}
    # Settlement slots last written to the radio (id -> psk). Empty at boot on
    # purpose: the first pass re-verifies idempotently, which also covers the
    # save having moved to a different radio.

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
            timed = combat.tick(world, now) + raids.tick(world, now)
            if timed:
                # Only the two ticks mutate state between messages, and every
                # message path already settles its own aftermath — so on a
                # quiet second there is nothing for the story/quest sweep to
                # find, and the SBC skips it instead of re-proving it.
                timed += dispatch.aftermath(world)   # expiry/raids/defeat/quests
            if timed:
                store.save(snapshot(world))
            send_and_track(timed)
            # A founding (or a key rotation) makes the radio stale: write the
            # settlement slots and swap in the reopened transport.
            new_transport = provision_settlements(world, transport, port, provisioned)
            if new_transport is not transport:
                transport = new_transport
                channels = channel_map(world)
                refresh_labels(world, channels)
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
