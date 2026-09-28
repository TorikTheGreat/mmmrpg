"""Opening the DM radio (and a player's, for the client and the RF scripts),
and checking the DM's is tuned like the players' radios.

Used by `HostSession` (boot, reconnection) and live provisioning, which
reopens the radio after writing its slots. Retries are spaced with
`Backoff`, never a busy loop: the host must keep serving while it waits."""

import sys
from dataclasses import dataclass
from pathlib import Path

from mmmrpg.engine.state import WorldState
from mmmrpg.transport.base import Transport
from mmmrpg.transport.channels import SEND_GAP

from .channel_plan import channel_map
from .settings import DEBUG


def warn_stderr(text: str) -> None:
    """Where the host's operator warnings go when no front-end collects them:
    stderr. The cockpit passes its own log instead — a Textual app swallows
    stdout/stderr, so anything printed there would never reach the GM."""
    print(f"WARNING: {text}", file=sys.stderr)


def dm_transport(port: str, world: WorldState, telemetry=None) -> Transport:
    """The DM radio on `port`, listening on the world's live channel map.
    Raises whatever the serial library raises when the radio isn't there."""
    # Imported here: the simulated front-ends (and tests) import the host
    # where the Meshtastic library isn't installed.
    from mmmrpg.transport.meshtastic_transport import MeshtasticTransport
    return MeshtasticTransport(port, channel_map(world), send_gap=SEND_GAP, debug=DEBUG,
                               telemetry=telemetry)


def player_transport(port: str, rooms: dict[str, int]) -> Transport:
    """A player's radio on `port`, listening on `rooms` (the channel name ->
    slot map it was provisioned with: `channel_plan.player_rooms`)."""
    from mmmrpg.transport.meshtastic_transport import MeshtasticTransport   # see dm_transport
    return MeshtasticTransport(port, rooms, send_gap=SEND_GAP)


def open_radio(port: str, world: WorldState, telemetry=None, *, attempts: int = 1,
               wait: float = 3.0, warn=warn_stderr):
    """Open the DM radio on the live channel map; None if it won't come up."""
    from mmmrpg.transport.provision import retry_through_reboot   # radio-only (see dm_transport)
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


def air_warnings(lora, path: Path | None = None) -> list[str]:
    """Compare the DM radio's LoRa settings (`lora`, from
    `MeshtasticTransport.lora_config()`; None without a radio) against
    `radio.toml` (or `path`). Read-only.

    A DM on another region, preset or frequency slot than the players hears
    none of them, and nothing else would say why. The host only warns: a
    LoRa write reboots the radio (and on fw 2.7.15 once cost the T-Beam its
    node id), so retuning the DM stays a deliberate act — run
    `scripts/setup_channels.py` on it."""
    # Imported here: radio.toml is validated against the Meshtastic enums,
    # and the host must import where that library isn't installed.
    from mmmrpg.transport.radio_config import RADIO_TOML, load_radio_config, lora_differences
    path = path or RADIO_TOML
    try:
        cfg = load_radio_config(path)
    except ValueError as e:
        return [str(e)]
    if cfg is None or lora is None:
        return []
    diffs = lora_differences(lora, cfg)
    return [f"DM radio lora.{name} is {old}, {path.name} says {new}: players tuned by "
            f"{path.name} may not hear this DM" for name, (old, new) in diffs.items()]
