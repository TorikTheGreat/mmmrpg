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
    allocate, readable_psk, warn_unallocated,
)
from transport.meshtastic_transport import MeshtasticTransport
from transport.radio_config import RADIO_TOML, load_radio_config, lora_differences
from transport.telemetry import Telemetry

from . import combat, delivery, dispatch, raids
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
ANNOUNCE_EVERY = 1800.0       # s between the DM's NodeInfo announcements (key for DMs)
ANNOUNCE_MIN_GAP = 60.0       # ...and at least this apart when answering a newcomer
SETTLEMENT_ATTEMPTS = 2                # in-loop provisioning; backoff retries later
RECONNECT_FIRST_WAIT = 5.0   # s before retrying a lost radio; doubles per failure
RECONNECT_MAX_WAIT = 60.0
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
    (`setup_channels.py`: the world's rooms by id, and the adventure's neutral
    frequencies `<base>1`, `<base>2`). So the label for a room is the
    *provisioned* name of the slot it currently rides — the name the stock
    app shows, and what a player needs to type `!atacar` in the right place.
    (For adventure rooms the engine derives the same name itself:
    `WorldState.channel_label`.)
    """
    provisioned = {slot: room
                   for room, slot in allocate(list(world.campaign.world.locations),
                                              WORLD_CHANNELS).items()}
    provisioned.update({slot: room
                        for room, slot in allocate(list(world.founded),
                                                   SETTLEMENT_SLOTS).items()})
    for inst in world.running.values():
        provisioned.update({slot: world.campaign.frequency(i, inst.adventure)
                            for i, slot in enumerate(ADVENTURE_CHANNELS)})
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


def adventure_channel_plan(world: WorldState) -> list[tuple[int, str, str]]:
    """(slot, channel-name, psk-base64) for the adventure slots: the running
    adventure's own frequencies if it names them, else the campaign's generic
    ones — which is what `setup_channels.py` writes, so it is also what the
    DM radio is assumed to hold at boot."""
    inst = next(iter(world.running.values()), None)
    adventure = inst.adventure if inst else None
    key = readable_psk(world.campaign.adventure_key(adventure))
    return [(slot, world.campaign.frequency(i, adventure), key)
            for i, slot in enumerate(ADVENTURE_CHANNELS)]


def _warn(text: str) -> None:
    """Where the host's operator warnings go when no front-end collects them:
    stderr. The cockpit passes its own log instead — a Textual app swallows
    stdout/stderr, so anything printed there would never reach the GM."""
    print(f"WARNING: {text}", file=sys.stderr)


def provision_live_channels(world: WorldState, transport, port: str,
                            provisioned: dict, warn=_warn) -> object:
    """Bring the DM radio up to date with what play changed: founded
    settlements, and the adventure slots when an adventure with its OWN
    frequencies starts (or ends, back to the generic ones).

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
    generic = [(slot, world.campaign.frequency(i), readable_psk(world.campaign.key_phrase))
               for i, slot in enumerate(ADVENTURE_CHANNELS)]
    adventure_plan = adventure_channel_plan(world)
    if adventure_plan != provisioned.get("__adventure__", generic):
        stale += adventure_plan
    now = time.monotonic()
    if not stale or now < provisioned.get("__next_try__", 0.0):
        return transport
    warn(f"provisioning live channels: {[name for _, name, _ in stale]}")
    # Undrained messages must survive the swap: the reader thread kept
    # accepting while we slept and sent, and a founding is exactly when
    # players are typing.
    pending_msgs = list(transport.receive())
    transport.close()
    try:
        raw_plan = [(slot, name, base64.b64decode(psk)) for slot, name, psk in stale]
        # Ours to overwrite: settlements, and every adventure frequency this
        # content can put in slots 4-5 (the generic and each adventure's own).
        ours = (set(world.campaign.settlements) | {name for _, name, _ in raw_plan}
                | {name for _, name, _ in generic}
                | {f for a in world.adventures.values() for f in a.channels})
        # Few attempts: this runs inside the game loop (nothing else is
        # served meanwhile), and a failure is retried later with backoff.
        if provision(port, raw_plan, ours, attempts=SETTLEMENT_ATTEMPTS):
            for _, name, psk in stale:
                provisioned[name] = psk
            if adventure_plan[0] in stale:
                provisioned["__adventure__"] = adventure_plan
            provisioned.pop("__failures__", None)
            provisioned.pop("__next_try__", None)
        else:
            _provision_backoff(provisioned, now, warn)
    except Exception as e:                      # noqa: BLE001 — a radio mid-reboot
        # throws serial errors; the game must outlive its own provisioning.
        warn(f"settlement provisioning error: {e}")
        _provision_backoff(provisioned, now, warn)
    # The reopen sits in the same danger window (the radio may still be
    # rebooting from the writes) — retry briefly rather than die holding
    # everyone's undelivered messages.
    fresh = open_radio(port, world, getattr(transport, "telemetry", None), attempts=5,
                       warn=warn)
    if fresh is None:
        # Still not back: hand it to the host's reconnection (spaced retries)
        # instead of dying — the undelivered messages go back where the
        # reconnect salvages them from.
        warn(f"the radio on {port} did not come back after provisioning; reconnecting")
        for msg in pending_msgs:
            transport.inject(msg)
        transport.lost = True
        return transport
    for msg in pending_msgs:
        fresh.inject(msg)
    return fresh


def open_radio(port: str, world: WorldState, telemetry=None, *, attempts: int = 1,
               wait: float = 3.0, warn=_warn):
    """Open the DM radio on the live channel map; None if it won't come up."""
    for attempt in range(attempts):
        try:
            return MeshtasticTransport(port, channel_map(world), dm_channel=DM_CHANNEL,
                                       send_gap=SEND_GAP, debug=DEBUG, telemetry=telemetry)
        except Exception as e:                  # noqa: BLE001 — a rebooting radio throws
            warn(f"radio not up yet ({e})")
            if attempt + 1 < attempts:
                time.sleep(wait)
    return None


def _provision_backoff(provisioned: dict, now: float, warn=_warn) -> None:
    """Exponential backoff for a failing provision — a foreign channel in the
    slot (which `provision` rightly refuses to clobber) would otherwise turn
    the main loop into a serial close/reopen storm."""
    failures = int(provisioned.get("__failures__", 0)) + 1
    provisioned["__failures__"] = failures
    provisioned["__next_try__"] = now + min(600.0, 30.0 * (2 ** failures))  # float, not a psk
    warn(f"settlement provisioning failed ({failures}x); next try in "
         f"{min(600, 30 * 2 ** failures)}s")


def load_blocklist(path: Path, previous: set[str], warn=_warn) -> set[str]:
    """Read the blocklist (a JSON array of node ids), tolerating a missing file.

    On a malformed file the *previous* list is kept: during a playtest, a
    botched edit must not silently unblock a spammer.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return set()
    except (OSError, json.JSONDecodeError) as e:
        warn(f"cannot read {path.name} ({e}); keeping previous blocklist")
        return previous
    if not isinstance(data, list) or not all(isinstance(n, str) for n in data):
        warn(f"{path.name} must be a JSON array of node ids; keeping previous blocklist")
        return previous
    return set(data)


def transition_aware_send(transport, replies, world, prev_map, on_send=None,
                          note=print):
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
    replies = delivery.pack(world, replies)   # packets, numbering, question last
    new_map = channel_map(world)
    if new_map != prev_map:
        transport.set_channels({**prev_map, **new_map})  # old feedback + new scene-set both land
        _emit(transport, replies, on_send)
        transport.set_channels(new_map)                  # settle: receive routes to the new rooms
        note(f"-> channels {new_map}")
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
    telemetry = Telemetry(TELEMETRY_PATH) if TELEMETRY_ON else None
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
        print(f"restored save {session.store.path.name}: {len(world.characters)} "
              f"characters, {len(world.running)} adventures running")
    if telemetry:
        telemetry.log("session_start",
                      detail=f"node={session.transport.node} world={world.world_locations}")
    print(f"DM node {session.transport.node} up on {port}  (debug={DEBUG}, "
          f"telemetry={TELEMETRY_PATH.name if telemetry else 'OFF'})")
    print(f"world: {session.channels}  |  adventures available: "
          f"{sorted(session.content.adventures)}  |  save: {session.store.path.name}  "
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


def air_warnings(transport, path: Path = RADIO_TOML) -> list[str]:
    """Read-only check of the DM radio against `radio.toml`.

    A DM on another region, preset or frequency slot than the players hears
    none of them, and nothing else would say why. The host only warns: a
    LoRa write reboots the radio (and on fw 2.7.15 once cost the T-Beam its
    node id), so retuning the DM stays a deliberate act — run
    `scripts/setup_channels.py` on it."""
    try:
        cfg = load_radio_config(path)
    except ValueError as e:
        return [str(e)]
    iface = getattr(transport, "_iface", None)
    if cfg is None or iface is None:
        return []
    diffs = lora_differences(iface.localNode.localConfig.lora, cfg)
    return [f"DM radio lora.{name} is {old}, {path.name} says {new}: players tuned by "
            f"{path.name} may not hear this DM" for name, (old, new) in diffs.items()]


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


class HostSession:
    """One live DM-node session: world + store + transport + channel map,
    with the loop body as a callable step.

    Extracted from `main()` so a front-end (the Textual cockpit) can embed
    the SAME loop instead of reimplementing it: `pump_once(now)` is one
    iteration — messages, ticks, provisioning — and `gm_apply(replies)` runs
    a GM mutation through the same save-then-send discipline every other
    mutation follows. `port=None` means simulated: no radio, no settlement
    provisioning, everything else identical."""

    def __init__(self, world: WorldState, store: JsonStore, transport, *,
                 port: str | None = None, telemetry=None,
                 on_rx=None, on_tx=None, on_note=None) -> None:
        self.world, self.store, self.transport = world, store, transport
        self.port, self.telemetry = port, telemetry
        self.on_rx = on_rx          # hooks: the cockpit's live log (or DEBUG prints)
        self.on_tx = on_tx
        self.on_note = on_note      # session events: remaps, blocklist reloads
        self.channels = channel_map(world)
        refresh_labels(world, self.channels)
        self.provisioned: dict = {}
        # Reconnection: how to reopen the radio, and when to try next.
        self.opener = ((lambda: open_radio(port, world, telemetry, warn=self._note))
                       if port else None)
        self._reopen_at = 0.0
        self._reopen_wait = RECONNECT_FIRST_WAIT
        self._salvaged: list = []            # inbox rescued from a lost link
        self._announce_at = 0.0              # first pump announces who the DM is
        self._announced = float("-inf")      # when it last did
        self._blocklist_mtime = _mtime(BLOCKLIST_PATH)
        world.blocked = load_blocklist(BLOCKLIST_PATH, set(), self._note)

    @classmethod
    def boot(cls, campaign_path, *, port: str | None = None, transport=None,
             telemetry=None, world_seed: int = 0, save_path=None,
             **hooks) -> "HostSession":
        """Load content, restore (or create) the world, open the transport.

        Raises ContentError/SaveError with readable messages — the caller
        decides how to show them. Pass `transport` explicitly for the
        simulator; with a `port`, the real radio is opened."""
        bundle = load_content(campaign_path)
        store = JsonStore(save_path or SAVES_DIR / f"{bundle.campaign.id}.json")
        saved = store.load()
        if saved is not None:
            world = restore(saved, bundle.campaign, bundle.origins,
                            **bundle.world_kwargs())
        else:
            world = WorldState.new(bundle.campaign, bundle.origins,
                                   **bundle.world_kwargs(), world_seed=world_seed)
        if transport is None:
            if port is None:
                raise ValueError("boot needs a port (radio) or a transport (sim)")
            channels = channel_map(world)
            refresh_labels(world, channels)
            transport = MeshtasticTransport(port, channels, dm_channel=DM_CHANNEL,
                                            send_gap=SEND_GAP, debug=DEBUG,
                                            telemetry=telemetry)
        session = cls(world, store, transport, port=port, telemetry=telemetry, **hooks)
        session.content = bundle
        return session

    def _note(self, text: str) -> None:
        """A session event or warning for the operator: the front-end's log
        when it gave one (the cockpit), stderr otherwise."""
        if self.on_note:
            self.on_note(text)
        else:
            _warn(text)

    def startup_warnings(self) -> list[str]:
        """What the operator must see before play starts: content hygiene,
        what a restore had to drop, and a DM radio tuned differently from
        `radio.toml`. Every front-end shows the same list."""
        content = getattr(self, "content", None)     # set by boot()
        return ((content.warnings() if content else []) + list(self.world.restore_notes)
                + air_warnings(self.transport))

    def send(self, replies) -> None:
        prev = self.channels
        self.channels = transition_aware_send(self.transport, replies, self.world,
                                              self.channels, on_send=self.on_tx,
                                              note=lambda _: None)   # noted below
        if self.channels != prev:
            refresh_labels(self.world, self.channels)
            self._note(f"canales: {self.channels}")
            if self.telemetry:
                self.telemetry.log("channels", detail=str(self.channels))

    def gm_apply(self, replies) -> None:
        """A GM mutation: save FIRST (even reply-less ops changed the world),
        then transmit — disk stays ahead of the radio, as always."""
        self.store.save(snapshot(self.world))
        self.send(replies)

    def rearm(self, now: float) -> None:
        """Restart interrupted turns and schedule raids (once, after boot)."""
        self.send(combat.rearm(self.world, now))
        raids.rearm(self.world, now)

    def _reconnect(self, now: float) -> bool:
        """Reopen a radio the library reported lost. True once linked again.

        Retries spaced out (doubling up to a minute): a radio mid-reboot
        refuses for a few seconds, one unplugged refuses until it's back —
        either way the node keeps its world and its unsent inbox, and the
        game resumes by itself instead of staying up but deaf."""
        if now < self._reopen_at:
            return False
        try:
            # Kept on the session, not in a local: a failed reopen must not
            # lose what the dead link had already heard.
            self._salvaged += list(self.transport.receive())
            self.transport.close()
        except Exception:                         # noqa: BLE001 — it's already gone
            pass
        fresh = self.opener() if self.opener else None
        if fresh is None:
            self._reopen_at = now + self._reopen_wait
            self._reopen_wait = min(self._reopen_wait * 2, RECONNECT_MAX_WAIT)
            self._note(f"radio perdida; reintento en {int(self._reopen_at - now)}s")
            return False
        for msg in self._salvaged:
            fresh.inject(msg)
        self._salvaged = []
        self.transport = fresh
        self.channels = channel_map(self.world)
        refresh_labels(self.world, self.channels)
        self._reopen_wait = RECONNECT_FIRST_WAIT
        self._announce_at = 0.0                   # tell the mesh again who we are
        self._note("radio reconectada")
        if self.telemetry:
            self.telemetry.log("reconnected", detail=f"port={self.port}")
        return True

    def pump_once(self, now: float) -> None:
        """One host-loop iteration: hot-reload, messages, ticks, provisioning."""
        if getattr(self.transport, "lost", False) and not self._reconnect(now):
            return                              # nothing to do until the radio is back
        announce = getattr(self.transport, "announce", None)
        take = getattr(self.transport, "take_newcomer", None)
        if take and take():
            # A radio just introduced itself: answer soon, not in half an hour.
            self._announce_at = min(self._announce_at, self._announced + ANNOUNCE_MIN_GAP)
        if announce and now >= self._announce_at:
            # New radios must learn the DM's key before their DMs can reach
            # it; a radio that just reconnected announces again too.
            try:
                announce()
                self._announced = now
                self._announce_at = now + ANNOUNCE_EVERY
            except Exception as e:                # noqa: BLE001 — never fatal
                # ...but retried soon: this is what lets new players talk.
                self._announce_at = now + ANNOUNCE_MIN_GAP
                self._note(f"anuncio de nodo falló: {e}")
        mtime = _mtime(BLOCKLIST_PATH)
        if mtime != self._blocklist_mtime:     # hot-reload: blocking mid-playtest
            self._blocklist_mtime = mtime      # must not need a restart
            self.world.blocked = load_blocklist(BLOCKLIST_PATH, self.world.blocked,
                                                self._note)
            self._note(f"blocklist: {len(self.world.blocked)} nodos")
        for msg in self.transport.receive():
            if self.on_rx:
                self.on_rx(msg)
            replies = dispatch.handle_message(self.world, msg, now)
            if replies:
                # Save BEFORE transmitting: once a reply is on the air the
                # players saw it happen; disk stays ahead of the radio.
                self.store.save(snapshot(self.world))
                if self.port is not None:
                    time.sleep(REPLY_DELAY)   # let the sender's radio free up
            self.send(replies)
        timed = dispatch.tick(self.world, now)
        if timed:
            self.store.save(snapshot(self.world))
        self.send(timed)
        if self.port is not None:
            # A founding (or key rotation) makes the radio stale: write the
            # settlement slots and swap in the reopened transport.
            new_transport = provision_live_channels(self.world, self.transport,
                                                  self.port, self.provisioned,
                                                  warn=self._note)
            if new_transport is not self.transport:
                self.transport = new_transport
                self._announce_at = 0.0           # a rebooted radio: say who we are again
                self.channels = channel_map(self.world)
                refresh_labels(self.world, self.channels)

    def close(self) -> None:
        self.store.save(snapshot(self.world))
        if self.telemetry:
            self.telemetry.log("session_end")
            self.telemetry.close()
        self.transport.close()


if __name__ == "__main__":
    raise SystemExit(main())
