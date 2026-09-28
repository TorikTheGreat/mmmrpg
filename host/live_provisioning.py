"""Rewriting the DM radio's channel slots while the game runs.

A founding (or a key rotation) and an adventure with its own frequencies
change what the DM radio must hold, in the middle of play. Channel writes can
reboot the radio, so this closes the live transport, writes, and hands back a
fresh one — keeping every message that arrived meanwhile.
"""

import time

from engine.state import WorldState
from transport.channels import ADVENTURE_CHANNELS, readable_psk

from .channel_plan import adventure_channel_plan, settlement_channel_plan
from .radio import warn_stderr, open_radio
from .settings import SETTLEMENT_ATTEMPTS

def provision_live_channels(world: WorldState, transport, port: str,
                            provisioned: dict, warn=warn_stderr) -> object:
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

def _provision_backoff(provisioned: dict, now: float, warn=warn_stderr) -> None:
    """Exponential backoff for a failing provision — a foreign channel in the
    slot (which `provision` rightly refuses to clobber) would otherwise turn
    the main loop into a serial close/reopen storm."""
    failures = int(provisioned.get("__failures__", 0)) + 1
    provisioned["__failures__"] = failures
    provisioned["__next_try__"] = now + min(600.0, 30.0 * (2 ** failures))  # float, not a psk
    warn(f"settlement provisioning failed ({failures}x); next try in "
         f"{min(600, 30 * 2 ** failures)}s")
