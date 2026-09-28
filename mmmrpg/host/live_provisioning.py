"""Rewriting the DM radio's channel slots while the game runs.

A founding (or a key rotation) and an adventure with its own frequencies
change what the DM radio must hold, in the middle of play. Channel writes can
reboot the radio, so this closes the live transport, writes, and hands back a
fresh one — keeping every message that arrived meanwhile.
"""

import base64
import time
from dataclasses import dataclass, field

from mmmrpg.engine.state import WorldState

from .channel_plan import (
    adventure_channel_plan, adventure_frequency_names, running_adventure,
    settlement_channel_plan,
)
from .radio import Backoff, open_radio, warn_stderr
from .settings import LIVE_PROVISION_ATTEMPTS


@dataclass
class ProvisionState:
    """What the DM radio was last written with, so only what play changed is
    rewritten: each settlement's key, and the adventure slots' plan."""
    settlement_keys: dict[str, str] = field(default_factory=dict)   # settlement id -> psk
    # None until first looked at: then the generic frequencies, as at boot.
    adventure_plan: list | None = None
    # A failing write (a stranger's channel in the slot, say) is retried
    # later — 1 min, then doubling up to 10 — never every loop pass.
    backoff: Backoff = field(default_factory=lambda: Backoff(first=60.0, cap=600.0))


def provision_live_channels(world: WorldState, transport, port: str,
                            state: ProvisionState, warn=warn_stderr) -> object:
    """Bring the DM radio up to date with what play changed: founded
    settlements, and the adventure slots when an adventure with its OWN
    frequencies starts (or ends, back to the generic ones).

    Channel writes can reboot the radio, so the live transport is closed, the
    slots are written on a fresh connection, and a new transport is returned
    (the caller swaps it in). The game pauses a few seconds exactly at the
    founding — narratable, and rare."""
    campaign = world.campaign
    stale_settlements = [(slot, name, psk) for slot, name, psk in settlement_channel_plan(world)
                         if state.settlement_keys.get(name) != psk]
    if state.adventure_plan is None:
        state.adventure_plan = adventure_channel_plan(campaign, None)
    adventure_plan = adventure_channel_plan(campaign, running_adventure(world))
    stale_adventure = adventure_plan if adventure_plan != state.adventure_plan else []
    # Settlement keys are stored base64 (a secret the players type); the
    # adventure plan is already raw bytes.
    raw_plan = ([(slot, name, base64.b64decode(psk)) for slot, name, psk in stale_settlements]
                + stale_adventure)
    now = time.monotonic()
    if not raw_plan or not state.backoff.ready(now):
        return transport
    warn(f"provisioning live channels: {[name for _, name, _ in raw_plan]}")
    # Undrained messages must survive the swap: the reader thread kept
    # accepting while we slept and sent, and a founding is exactly when
    # players are typing.
    pending_msgs = list(transport.receive())
    transport.close()
    try:
        # Imported here: the host must import where the Meshtastic library
        # isn't installed (the simulated front-ends never get this far).
        from mmmrpg.transport.provision import provision
        # Ours to overwrite: settlements, and every adventure frequency this
        # content can put in the adventure slots (the generic and each
        # adventure's own).
        ours = (set(campaign.settlements) | {name for _, name, _ in raw_plan}
                | adventure_frequency_names(campaign, world.adventures.values()))
        # Few attempts: this runs inside the game loop (nothing else is
        # served meanwhile), and a failure is retried later with backoff.
        if provision(port, raw_plan, ours, attempts=LIVE_PROVISION_ATTEMPTS):
            for _, name, psk in stale_settlements:
                state.settlement_keys[name] = psk
            if stale_adventure:
                state.adventure_plan = adventure_plan
            state.backoff.reset()
        else:
            _back_off(state, now, warn)
    except Exception as e:                      # noqa: BLE001 — a radio mid-reboot
        # throws serial errors; the game must outlive its own provisioning.
        warn(f"live channel provisioning error: {e}")
        _back_off(state, now, warn)
    # The reopen sits in the same danger window (the radio may still be
    # rebooting from the writes) — retry briefly rather than die holding
    # everyone's undelivered messages.
    fresh = open_radio(port, world, transport.telemetry, attempts=5,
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


def _back_off(state: ProvisionState, now: float, warn) -> None:
    wait = state.backoff.failed(now)
    warn(f"live channel provisioning failed ({state.backoff.failures}x); "
         f"next try in {int(wait)}s")

