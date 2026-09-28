"""Opening the DM radio, and checking it is tuned like the players' radios."""

import sys
import time
from pathlib import Path

from engine.state import WorldState
from transport.channels import DM_CHANNEL, SEND_GAP
from transport.meshtastic_transport import MeshtasticTransport
from transport.radio_config import RADIO_TOML, load_radio_config, lora_differences

from .channel_plan import channel_map
from .settings import DEBUG

def warn_stderr(text: str) -> None:
    """Where the host's operator warnings go when no front-end collects them:
    stderr. The cockpit passes its own log instead — a Textual app swallows
    stdout/stderr, so anything printed there would never reach the GM."""
    print(f"WARNING: {text}", file=sys.stderr)

def open_radio(port: str, world: WorldState, telemetry=None, *, attempts: int = 1,
               wait: float = 3.0, warn=warn_stderr):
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
