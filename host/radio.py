"""Opening the DM radio, and checking it is tuned like the players' radios.

Used by `HostSession` (boot, reconnection) and live provisioning, which
reopens the radio after writing its slots. Retries are spaced with
`Backoff`, never a busy loop: the host must keep serving while it waits."""

import sys
from dataclasses import dataclass
from pathlib import Path

from engine.state import WorldState
from transport.channels import ANNOUNCE_SLOT, SEND_GAP
from transport.meshtastic_transport import MeshtasticTransport
from transport.provision import retry_through_reboot
from transport.radio_config import RADIO_TOML, load_radio_config, lora_differences

from .channel_plan import channel_map
from .settings import DEBUG


def warn_stderr(text: str) -> None:
    """Where the host's operator warnings go when no front-end collects them:
    stderr. The cockpit passes its own log instead — a Textual app swallows
    stdout/stderr, so anything printed there would never reach the GM."""
    print(f"WARNING: {text}", file=sys.stderr)


def dm_transport(port: str, world: WorldState, telemetry=None) -> MeshtasticTransport:
    """The DM radio on `port`, listening on the world's live channel map.
    Raises whatever the serial library raises when the radio isn't there."""
    return MeshtasticTransport(port, channel_map(world), announce_slot=ANNOUNCE_SLOT,
                               send_gap=SEND_GAP, debug=DEBUG, telemetry=telemetry)


def open_radio(port: str, world: WorldState, telemetry=None, *, attempts: int = 1,
               wait: float = 3.0, warn=warn_stderr):
    """Open the DM radio on the live channel map; None if it won't come up."""
    return retry_through_reboot(lambda _: dm_transport(port, world, telemetry),
                                attempts=attempts, wait=wait, label="open radio", log=warn)


@dataclass
class Backoff:
    """When to try a failing thing again without blocking the game loop: the
    wait starts at `first` and doubles on each failure up to `cap`.

    A radio mid-reboot refuses for seconds, one unplugged until it's back,
    and a slot holding a stranger's channel forever — retrying every loop
    pass would turn any of them into a serial close/reopen storm."""
    first: float
    cap: float
    failures: int = 0
    next_try: float = 0.0

    def ready(self, now: float) -> bool:
        return now >= self.next_try

    def failed(self, now: float) -> float:
        """Record a failure; returns the wait until the next try."""
        wait = min(self.cap, self.first * 2 ** self.failures)
        self.failures += 1
        self.next_try = now + wait
        return wait

    def reset(self) -> None:
        self.failures, self.next_try = 0, 0.0


def air_warnings(lora, path: Path = RADIO_TOML) -> list[str]:
    """Compare the DM radio's LoRa settings (`lora`, from
    `MeshtasticTransport.lora_config()`; None without a radio) against
    `radio.toml`. Read-only.

    A DM on another region, preset or frequency slot than the players hears
    none of them, and nothing else would say why. The host only warns: a
    LoRa write reboots the radio (and on fw 2.7.15 once cost the T-Beam its
    node id), so retuning the DM stays a deliberate act — run
    `scripts/setup_channels.py` on it."""
    try:
        cfg = load_radio_config(path)
    except ValueError as e:
        return [str(e)]
    if cfg is None or lora is None:
        return []
    diffs = lora_differences(lora, cfg)
    return [f"DM radio lora.{name} is {old}, {path.name} says {new}: players tuned by "
            f"{path.name} may not hear this DM" for name, (old, new) in diffs.items()]
