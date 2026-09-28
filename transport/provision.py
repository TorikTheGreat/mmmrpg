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
REBOOT_WAIT = 15                         # s for a rebooting ESP32 radio to re-enumerate


def provision(port: str, plan: Plan, ours: set[str], log=print,
              attempts: int = 6) -> bool:
    """Make the radio hold every (slot, name, psk) of `plan`; True on success.

    Idempotent: correct slots are left alone. `ours` is every channel name we
    are allowed to overwrite — anything else in a wanted slot aborts that slot
    loudly instead of destroying a stranger's channel."""
    wanted = {name for _, name, _ in plan}
    for attempt in range(1, attempts + 1):
        try:
            _write_missing(port, plan, ours, log)
            present = verify(port, plan)
        except Exception as e:
            # ESP32 boards (T-Deck, T-Beam, Heltec) may REBOOT on a channel
            # write: the USB port vanishes mid-session and the reconnect
            # times out. That is not a failure of the plan — wait for the
            # radio to come back and let the idempotent loop finish the job.
            log(f"provision attempt {attempt}: radio dropped ({type(e).__name__})")
            if attempt < attempts:                     # no wait after the last
                time.sleep(REBOOT_WAIT)
            continue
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
        pending = []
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
            pending.append((slot, name, psk))
        if not pending:
            return
        # One settings transaction for the whole plan: the firmware holds
        # every channel change in memory and saves ONCE at commit. Writing
        # channel-by-channel saved (and on ESP32 boards could drop USB) after
        # each one — the T-Deck lost the write that landed mid-restart.
        node.beginSettingsTransaction()
        for slot, name, psk in pending:
            ch = node.channels[slot]
            ch.role = SECONDARY
            ch.settings.name = name
            ch.settings.psk = psk
            node.writeChannel(slot)
            time.sleep(0.5)                                # pace the admin messages
            log(f"  staged {name!r} at slot {slot}")
        node.commitSettingsTransaction()
        time.sleep(2)                                      # let the single save land
        log(f"  committed {len(pending)} channel(s) in one save")
    finally:
        iface.close()


def _is_correct(ch, name: str, psk: bytes) -> bool:
    """A slot is correct only if it is our secondary with the right name AND PSK."""
    return (ch.role == SECONDARY and ch.settings.name == name
            and bytes(ch.settings.psk) == psk)


def tune(port: str, cfg, log=print, attempts: int = 4) -> bool:
    """Make the radio's air settings match `cfg` (a RadioConfig): region,
    preset, frequency slot and — only if the organizer set one — power.
    True once a fresh connection reads them back right.

    A LoRa write reboots the radio, so each pass opens its own connection,
    and a dropped link is waited out like in `provision`."""
    from .radio_config import apply_lora, lora_differences

    for attempt in range(1, attempts + 1):
        try:
            iface = SerialInterface(devPath=port)
            try:
                if not lora_differences(iface.localNode.localConfig.lora, cfg):
                    return True
                changes = apply_lora(iface.localNode, cfg)
                for name, (old, new) in changes.items():
                    log(f"  lora.{name}: {old} -> {new}")
            finally:
                iface.close()
        except Exception as e:
            log(f"tune attempt {attempt}: radio dropped ({type(e).__name__})")
        if attempt < attempts:
            time.sleep(REBOOT_WAIT)          # the write reboots it: let it come back
    return False
