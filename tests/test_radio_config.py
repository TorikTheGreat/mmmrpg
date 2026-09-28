"""radio.toml: the organizer's air settings, and the one-QR join link.

Marco, 2026-09-27: power is the organizer's call (a one-shot in one house
wants it low), so it is optional — left out, nothing we hand a player sets
their power."""

import base64

import pytest
from meshtastic.protobuf import apponly_pb2, config_pb2

from engine.mesh_host import air_warnings
from transport.radio_config import (
    RADIO_TOML, apply_lora, join_url, load_radio_config, lora_differences,
)

LoRa = config_pb2.Config.LoRaConfig
KEY = bytes(range(16))
PLAN = [(1, "plaza", KEY), (2, "tienda", KEY), (3, "taberna", KEY),
        (4, "aventura1", KEY), (5, "aventura2", KEY)]


def _write(tmp_path, body):
    p = tmp_path / "radio.toml"
    p.write_text("[radio]\n" + body)
    return p


def _decode(url):
    frag = url.split("#", 1)[1]
    return apponly_pb2.ChannelSet.FromString(base64.urlsafe_b64decode(frag + "=" * (-len(frag) % 4)))


def test_the_shipped_radio_toml_loads_and_leaves_power_alone():
    cfg = load_radio_config(RADIO_TOML)
    assert cfg is not None and cfg.tx_power is None
    assert "tx_power" not in cfg.wanted()


def test_a_missing_file_means_radios_are_left_as_they_are(tmp_path):
    assert load_radio_config(tmp_path / "nope.toml") is None


def test_an_organizer_can_set_a_low_power(tmp_path):
    cfg = load_radio_config(_write(tmp_path, 'region = "US"\nslot = 40\ntx_power = 5\n'))
    assert cfg.wanted()["tx_power"] == 5 and cfg.preset == "LONG_FAST"


@pytest.mark.parametrize("body, field", [
    ('region = "MARTE"\n', "region"),
    ('region = "US"\npreset = "TURBO_LENTO"\n', "preset"),
    ('region = "US"\nslot = -1\n', "slot"),
    ('region = "US"\ntx_power = 99\n', "tx_power"),
    ('region = "US"\ntx_power = "bajo"\n', "tx_power"),
])
def test_a_bad_value_is_named(tmp_path, body, field):
    with pytest.raises(ValueError, match=field):
        load_radio_config(_write(tmp_path, body))


def test_only_wrong_fields_are_written_and_power_is_never_touched_unset(tmp_path):
    cfg = load_radio_config(_write(tmp_path, 'region = "US"\nslot = 40\n'))

    class Node:
        def __init__(self):
            self.localConfig = config_pb2.Config()
            self.localConfig.lora.region = LoRa.RegionCode.Value("US")
            self.localConfig.lora.use_preset = True
            self.localConfig.lora.tx_power = 17      # the player's own choice
            self.written = []

        def writeConfig(self, section):
            self.written.append(section)

    node = Node()
    assert set(apply_lora(node, cfg)) == {"channel_num"}
    assert node.localConfig.lora.channel_num == 40 and node.localConfig.lora.tx_power == 17
    assert node.written == ["lora"]
    assert apply_lora(node, cfg) == {} and node.written == ["lora"]   # idempotent


def test_the_join_link_carries_every_channel_and_the_air(tmp_path):
    cfg = load_radio_config(_write(tmp_path, 'region = "US"\nslot = 40\n'))
    cs = _decode(join_url(PLAN, cfg))
    assert [s.name for s in cs.settings] == ["", "plaza", "tienda", "taberna",
                                             "aventura1", "aventura2"]
    assert cs.settings[0].psk == b"\x01"                 # the stock primary stays
    assert all(s.psk == KEY for s in cs.settings[1:])
    lora = cs.lora_config
    assert (lora.region, lora.channel_num, lora.use_preset, lora.tx_enabled) == \
        (LoRa.RegionCode.Value("US"), 40, True, True)
    assert lora.tx_power == 0                            # 0 = the radio's own default


def test_the_join_link_carries_the_organizers_power(tmp_path):
    cfg = load_radio_config(_write(tmp_path, 'region = "US"\ntx_power = 5\n'))
    assert _decode(join_url(PLAN, cfg)).lora_config.tx_power == 5


def test_a_join_link_refuses_gaps_in_the_slots(tmp_path):
    cfg = load_radio_config(_write(tmp_path, 'region = "US"\n'))
    with pytest.raises(ValueError, match="without gaps"):
        join_url([(1, "plaza", KEY), (3, "taberna", KEY)], cfg)


def test_the_host_warns_when_its_radio_is_on_another_slot(tmp_path):
    path = _write(tmp_path, 'region = "US"\nslot = 40\n')

    class Iface:
        class localNode:
            localConfig = config_pb2.Config()

    Iface.localNode.localConfig.lora.region = LoRa.RegionCode.Value("US")
    Iface.localNode.localConfig.lora.use_preset = True

    class Transport:
        _iface = Iface

    warnings = air_warnings(Transport, path)
    assert len(warnings) == 1 and "channel_num" in warnings[0]
    Iface.localNode.localConfig.lora.channel_num = 40
    assert air_warnings(Transport, path) == []
    assert air_warnings(object(), path) == []            # simulator: no radio, no check
