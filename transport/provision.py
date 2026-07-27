"""Writing channel slots on a radio — shared by the provisioning script and
the DM host's runtime settlement provisioning.

Writing channel settings over serial is flaky (the node may reboot slots,
acks lag), so the contract is write -> verify -> retry, trusting only what a
fresh connection reads back. Two hard rules baked in: slot 0 (LongFast) is
never touched, and a slot holding a channel whose name we don't recognize is
refused, not clobbered — it's somebody else's.

Each call opens its own SerialInterface: channel writes can reboot the node,
which would orphan a long-lived connection. Callers holding a live transport
on the same port must close it first and reopen after.
"""

from __future__ import annotations

import time

from meshtastic.serial_interface import SerialInterface

from .channels import PRIMARY_CHANNEL

SECONDARY = 2                    # meshtastic Channel.Role.SECONDARY

Plan = list[tuple[int, str, bytes]]      # (slot, channel name, raw PSK)


def provision(port: str, plan: Plan, ours: set[str], log=print,
              attempts: int = 3) -> bool:
    """Make the radio hold every (slot, name, psk) of `plan`; True on success.

    Idempotent: correct slots are left alone. `ours` is every channel name we
    are allowed to overwrite — anything else in a wanted slot aborts that slot
    loudly instead of destroying a stranger's channel."""
    wanted = {name for _, name, _ in plan}
    for attempt in range(1, attempts + 1):
        _write_missing(port, plan, ours, log)
        present = verify(port, plan)
        if wanted <= present:
            return True
        log(f"provision attempt {attempt}: still missing/wrong "
            f"{sorted(wanted - present)} — retrying")
    return False


def verify(port: str, plan: Plan) -> set[str]:
    """The names of `plan` the radio currently holds correctly (name AND psk)."""
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        return {name for slot, name, psk in plan
                if _is_correct(node.channels[slot], name, psk)}
    finally:
        iface.close()


def _write_missing(port: str, plan: Plan, ours: set[str], log) -> None:
    iface = SerialInterface(devPath=port)
    try:
        node = iface.localNode
        for slot, name, psk in plan:
            if slot == PRIMARY_CHANNEL:
                continue                                   # never touch LongFast
            ch = node.channels[slot]
            if _is_correct(ch, name, psk):
                continue                                   # already right — idempotent
            existing = ch.settings.name
            if ch.role == SECONDARY and existing and existing not in ours:
                log(f"  refusing to overwrite foreign channel {existing!r} at slot {slot}")
                continue                                   # fail loud rather than clobber
            if existing and existing != name:
                log(f"  recycling slot {slot}: {existing!r} -> {name!r}")
            ch.role = SECONDARY
            ch.settings.name = name
            ch.settings.psk = psk
            node.writeChannel(slot)
            time.sleep(0.5)                                # let the radio apply it
            log(f"  wrote {name!r} at slot {slot}")
    finally:
        iface.close()


def _is_correct(ch, name: str, psk: bytes) -> bool:
    """A slot is correct only if it is our secondary with the right name AND PSK."""
    return (ch.role == SECONDARY and ch.settings.name == name
            and bytes(ch.settings.psk) == psk)
