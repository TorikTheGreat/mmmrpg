"""`HostSession`: one live DM-node session, as a loop step every front-end
embeds (the command line in `__main__`, the Textual cockpit, the player
client's simulated hub, the RF scenarios).

Sending across a remap is subtle: one command (a killing blow that ends an
adventure) can produce replies for the room being left *and* for where its
members land, while the map has already changed underneath.
`transition_aware_send` handles both — see its docstring.
"""

import json
import time
from pathlib import Path

from engine import combat, delivery, dispatch, raids
from engine.loader import Content, load_content
from engine.state import WorldState
from engine.saves import JsonSaveFile, restore, snapshot
from transport.base import Transport
from transport.meshtastic_transport import MeshtasticTransport

from .channel_plan import channel_map, refresh_labels
from .live_provisioning import ProvisionState, provision_live_channels
from .radio import Backoff, air_warnings, dm_transport, open_radio, warn_stderr
from .settings import (
    ANNOUNCE_EVERY, ANNOUNCE_MIN_GAP, BLOCKLIST_PATH, RECONNECT_FIRST_WAIT, RECONNECT_MAX_WAIT,
    REPLY_DELAY, SAVES_DIR,
)


def load_blocklist(path: Path, previous: set[str], warn=warn_stderr) -> set[str]:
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


def _emit(transport, replies, on_send) -> None:
    dispatch.send(transport, replies)
    if on_send:
        for r in replies:
            on_send(r)


def _mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


class HostSession:
    """One live DM-node session: world + save file + transport + channel map,
    with the loop body as a callable step.

    Every front-end embeds the SAME loop instead of reimplementing it:
    `pump_once(now)` is one iteration — link, messages, ticks, provisioning —
    and `gm_apply(replies)` runs a GM mutation through the same
    save-then-send discipline every other mutation follows. `port=None`
    means simulated: no radio, no settlement provisioning, everything else
    identical."""

    def __init__(self, world: WorldState, save_file: JsonSaveFile, transport: Transport, *,
                 content: Content | None = None, port: str | None = None, telemetry=None,
                 on_rx=None, on_tx=None, on_note=None) -> None:
        self.world, self.save_file, self.transport = world, save_file, transport
        self.content = content      # the loaded bundle, for its hygiene warnings
        self.port, self.telemetry = port, telemetry
        self.on_rx = on_rx          # hooks: the cockpit's live log (or DEBUG prints)
        self.on_tx = on_tx
        self.on_note = on_note      # session events: remaps, blocklist reloads
        self._remap()
        self.provisioned = ProvisionState()
        # Reconnection: how to reopen the radio, and when to try next.
        self.opener = ((lambda: open_radio(port, world, telemetry, warn=self._note))
                       if port else None)
        self._reopen = Backoff(first=RECONNECT_FIRST_WAIT, cap=RECONNECT_MAX_WAIT)
        self._salvaged: list = []            # inbox rescued from a lost link
        self._announce_at = 0.0              # first pump announces who the DM is
        self._announced = float("-inf")      # when it last did
        self._blocklist_mtime = _mtime(BLOCKLIST_PATH)
        world.blocked = load_blocklist(BLOCKLIST_PATH, set(), self._note)

    @classmethod
    def boot(cls, campaign_path, *, port: str | None = None, transport: Transport | None = None,
             telemetry=None, world_seed: int = 0, save_path=None,
             **hooks) -> "HostSession":
        """Load content, restore (or create) the world, open the transport.

        Raises ContentError/SaveError with readable messages — the caller
        decides how to show them. Pass `transport` explicitly for the
        simulator; with a `port`, the real radio is opened."""
        bundle = load_content(campaign_path)
        save_file = JsonSaveFile(save_path or SAVES_DIR / f"{bundle.campaign.id}.json")
        saved = save_file.load()
        if saved is not None:
            world = restore(saved, bundle)
        else:
            world = WorldState.new(bundle.campaign, bundle.origins,
                                   **bundle.world_kwargs(), world_seed=world_seed)
        if transport is None:
            if port is None:
                raise ValueError("boot needs a port (radio) or a transport (sim)")
            transport = dm_transport(port, world, telemetry)
        return cls(world, save_file, transport, content=bundle, port=port,
                   telemetry=telemetry, **hooks)

    def _note(self, text: str) -> None:
        """A session event or warning for the operator: the front-end's log
        when it gave one (the cockpit), stderr otherwise."""
        if self.on_note:
            self.on_note(text)
        else:
            warn_stderr(text)

    def startup_warnings(self) -> list[str]:
        """What the operator must see before play starts: content hygiene,
        what a restore had to drop, and a DM radio tuned differently from
        `radio.toml`. Every front-end shows the same list."""
        lora = (self.transport.lora_config()
                if isinstance(self.transport, MeshtasticTransport) else None)
        return ((self.content.warnings() if self.content else [])
                + list(self.world.restore_notes) + air_warnings(lora))

    def send(self, replies) -> None:
        """Transmit `replies` (see `transition_aware_send`). When they moved
        rooms onto other slots, the engine's channel labels follow and the
        operator (and telemetry) hear about the new map."""
        prev = self.channels
        self.channels = transition_aware_send(self.transport, replies, self.world,
                                              self.channels, on_send=self.on_tx,
                                              note=lambda _: None)   # noted below
        if self.channels != prev:
            refresh_labels(self.world, self.channels)
            self._note(f"channels: {self.channels}")
            if self.telemetry:
                self.telemetry.log("channels", detail=str(self.channels))

    def gm_apply(self, replies) -> None:
        """A GM mutation: save FIRST (even reply-less ops changed the world),
        then transmit — disk stays ahead of the radio, as always."""
        self.save_file.save(snapshot(self.world))
        self.send(replies)

    def rearm(self, now: float) -> None:
        """Restart interrupted turns and schedule raids (once, after boot)."""
        self.send(combat.rearm(self.world, now))
        raids.rearm(self.world, now)

    def pump_once(self, now: float) -> None:
        """One host-loop iteration: link, announcement, blocklist hot-reload,
        messages, ticks, live provisioning."""
        if not self._ensure_link(now):
            return                              # nothing to do until the radio is back
        self._maybe_announce(now)
        self._reload_blocklist()
        self._handle_inbox(now)
        self._run_ticks(now)
        self._sync_live_channels()

    def close(self) -> None:
        self.save_file.save(snapshot(self.world))
        if self.telemetry:
            self.telemetry.log("session_end")
            self.telemetry.close()
        self.transport.close()

    # --- the steps of one pump -----------------------------------------
    def _ensure_link(self, now: float) -> bool:
        """True when the transport is usable (reconnecting a lost one first)."""
        return not self.transport.lost or self._reconnect(now)

    def _reconnect(self, now: float) -> bool:
        """Reopen a radio the library reported lost. True once linked again.

        Retries spaced out (doubling up to a minute): a radio mid-reboot
        refuses for a few seconds, one unplugged refuses until it's back —
        either way the node keeps its world and its unsent inbox, and the
        game resumes by itself instead of staying up but deaf."""
        if not self._reopen.ready(now):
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
            wait = self._reopen.failed(now)
            self._note(f"radio lost; retrying in {int(wait)}s")
            return False
        for msg in self._salvaged:
            fresh.inject(msg)
        self._salvaged = []
        self._adopt_transport(fresh)
        self._reopen.reset()
        self._note("radio reconnected")
        if self.telemetry:
            self.telemetry.log("reconnected", detail=f"port={self.port}")
        return True

    def _maybe_announce(self, now: float) -> None:
        """Tell the mesh who the DM is, when due. New radios must learn the
        DM's key before their DMs can reach it; a radio that just reconnected
        announces again too."""
        if self.transport.take_newcomer():
            # A radio just introduced itself: answer soon, not in half an hour.
            self._announce_at = min(self._announce_at, self._announced + ANNOUNCE_MIN_GAP)
        if now < self._announce_at:
            return
        try:
            self.transport.announce()
            self._announced = now
            self._announce_at = now + ANNOUNCE_EVERY
        except Exception as e:                    # noqa: BLE001 — never fatal
            # ...but retried soon: this is what lets new players talk.
            self._announce_at = now + ANNOUNCE_MIN_GAP
            self._note(f"node announcement failed: {e}")

    def _reload_blocklist(self) -> None:
        """Hot-reload: blocking a node mid-playtest must not need a restart."""
        mtime = _mtime(BLOCKLIST_PATH)
        if mtime == self._blocklist_mtime:
            return
        self._blocklist_mtime = mtime
        self.world.blocked = load_blocklist(BLOCKLIST_PATH, self.world.blocked, self._note)
        self._note(f"blocklist: {len(self.world.blocked)} nodes")

    def _handle_inbox(self, now: float) -> None:
        for msg in self.transport.receive():
            if self.on_rx:
                self.on_rx(msg)
            replies = dispatch.handle_message(self.world, msg, now)
            if replies:
                # Save BEFORE transmitting: once a reply is on the air the
                # players saw it happen; disk stays ahead of the radio.
                self.save_file.save(snapshot(self.world))
                if self.port is not None:
                    time.sleep(REPLY_DELAY)   # let the sender's radio free up
            self.send(replies)

    def _run_ticks(self, now: float) -> None:
        timed = dispatch.tick(self.world, now)
        if timed:
            self.save_file.save(snapshot(self.world))
        self.send(timed)

    def _sync_live_channels(self) -> None:
        """A founding (or key rotation) makes the radio stale: write the
        settlement slots and swap in the reopened transport."""
        if self.port is None:
            return
        fresh = provision_live_channels(self.world, self.transport, self.port,
                                        self.provisioned, warn=self._note)
        if fresh is not self.transport:
            self._adopt_transport(fresh)

    # --- helpers -------------------------------------------------------
    def _adopt_transport(self, fresh: Transport) -> None:
        """Swap in a reopened transport: it listens on the current map, and a
        rebooted radio must tell the mesh again who it is."""
        self.transport = fresh
        self._remap()
        self._announce_at = 0.0

    def _remap(self) -> None:
        """Recompute the live room -> slot map and the engine's labels for it."""
        self.channels = channel_map(self.world)
        refresh_labels(self.world, self.channels)
