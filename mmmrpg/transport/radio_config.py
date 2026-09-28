"""How the game's radios are tuned: region, modem preset, frequency slot and,
optionally, transmit power — read from `radio.toml`.

This is the organizer's file, not the campaign's: the same campaign can run
across a city or around one table (Marco, 2026-09-27: a one-shot among
friends in one house wants a low power set once, so nobody has to think
about it). Everything a player's radio needs therefore comes from two
places: the content (channel names and keys) and this file (the air).

`tx_power` is optional ON PURPOSE. Left out, nothing we hand a player — the
provisioning script or the QR — sets their power: the bench's 5 dBm was for
radios sitting side by side, and a player should get their radio's own
default unless the organizer decided otherwise.

Consumers: `scripts/setup_channels.py` (writes a player's radio, and builds
the one-QR join link) and the DM host (checks its own radio at startup).
"""

from __future__ import annotations

import base64
import tomllib
from dataclasses import dataclass
from pathlib import Path

from meshtastic.protobuf import apponly_pb2, channel_pb2, config_pb2

ROOT = Path(__file__).resolve().parents[2]   # the repo root (mmmrpg/<pkg>/this.py)
RADIO_TOML = ROOT / "radio.toml"
JOIN_URL_BASE = "https://meshtastic.org/e/#"   # what the Meshtastic apps import

LoRa = config_pb2.Config.LoRaConfig
DEFAULT_PRIMARY_PSK = b"\x01"      # the stock LongFast key: players keep the public mesh
DEFAULT_HOP_LIMIT = 3


@dataclass(frozen=True)
class RadioConfig:
    region: str                 # a LoRaConfig.RegionCode name, e.g. "US"
    preset: str                 # a LoRaConfig.ModemPreset name, e.g. "LONG_FAST"
    slot: int                   # LoRa channel_num; 0 = the preset's default slot
    tx_power: int | None        # dBm, or None = never set it on anyone's radio

    def wanted(self) -> dict[str, int | bool]:
        """The LoRa fields we manage, as proto values. Power only if set."""
        fields: dict[str, int | bool] = {
            "use_preset": True,
            "modem_preset": LoRa.ModemPreset.Value(self.preset),
            "region": LoRa.RegionCode.Value(self.region),
            "channel_num": self.slot,
        }
        if self.tx_power is not None:
            fields["tx_power"] = self.tx_power
        return fields


def load_radio_config(path: Path = RADIO_TOML) -> RadioConfig | None:
    """Read and validate `radio.toml`; None if the file doesn't exist (the
    radios are then left as they are). Raises ValueError naming the field."""
    if not path.exists():
        return None
    with path.open("rb") as f:
        data = tomllib.load(f).get("radio", {})
    region = str(data.get("region", "")).upper()
    if region not in LoRa.RegionCode.keys() or region == "UNSET":
        raise ValueError(f"{path.name}: [radio] region {region!r} is not a Meshtastic "
                         f"region (e.g. US, EU_868, ANZ)")
    preset = str(data.get("preset", "LONG_FAST")).upper()
    if preset not in LoRa.ModemPreset.keys():
        raise ValueError(f"{path.name}: [radio] preset {preset!r} is not a modem preset "
                         f"(e.g. LONG_FAST, MEDIUM_FAST)")
    slot = data.get("slot", 0)
    if not isinstance(slot, int) or isinstance(slot, bool) or slot < 0:
        raise ValueError(f"{path.name}: [radio] slot must be a whole number >= 0 "
                         f"(0 = the preset's default slot)")
    tx_power = data.get("tx_power")
    if tx_power is not None and (not isinstance(tx_power, int) or isinstance(tx_power, bool)
                                 or not 1 <= tx_power <= 30):
        raise ValueError(f"{path.name}: [radio] tx_power must be 1-30 dBm, or left out "
                         f"to not touch the players' power")
    return RadioConfig(region=region, preset=preset, slot=slot, tx_power=tx_power)


def lora_differences(current, cfg: RadioConfig) -> dict[str, tuple]:
    """{field: (current, wanted)} for every managed field the radio has wrong."""
    return {name: (getattr(current, name), value)
            for name, value in cfg.wanted().items()
            if getattr(current, name) != value}


def apply_lora(node, cfg: RadioConfig) -> dict[str, tuple]:
    """Write the managed LoRa fields that differ on `node` (a meshtastic
    localNode). Returns what changed; an empty dict means nothing was
    written. A LoRa write REBOOTS the radio: the caller must reconnect."""
    lora = node.localConfig.lora
    changes = lora_differences(lora, cfg)
    if changes:
        for name, (_, value) in changes.items():
            setattr(lora, name, value)
        node.writeConfig("lora")
    return changes


def join_url(plan: list[tuple[int, str, bytes]], cfg: RadioConfig) -> str:
    """The one link (or QR) that tunes a blank radio for the game: every game
    channel plus the air settings. Verified 2026-09-27: a factory-reset
    Heltec scanned it with the phone app and matched script provisioning.

    A channel set is positional — entry k lands on slot k — so the plan must
    fill slots 1..n with no gaps; slot 0 is the stock primary (LongFast), so
    joining the game doesn't take the player off the public mesh's channel."""
    slots = [slot for slot, _, _ in plan]
    if sorted(slots) != list(range(1, len(plan) + 1)):
        raise ValueError(f"a join link needs channels in slots 1..{len(plan)} "
                         f"without gaps, got {sorted(slots)}")
    cs = apponly_pb2.ChannelSet()
    cs.settings.append(channel_pb2.ChannelSettings(psk=DEFAULT_PRIMARY_PSK))
    for _, name, psk in sorted(plan):
        cs.settings.append(channel_pb2.ChannelSettings(name=name, psk=psk))
    lora = cs.lora_config
    for name, value in cfg.wanted().items():
        setattr(lora, name, value)
    lora.hop_limit = DEFAULT_HOP_LIMIT
    lora.tx_enabled = True
    # Unset tx_power stays 0: the radio's own default, not a number we chose.
    encoded = base64.urlsafe_b64encode(cs.SerializeToString()).decode().rstrip("=")
    return JOIN_URL_BASE + encoded
