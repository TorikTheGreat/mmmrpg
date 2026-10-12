"""The transport contract over the simulator, plus payload splitting."""

from mmmrpg.engine.message import Message
from mmmrpg.transport.sim import SimTransport, parse_line


# --- simulated transport contract -------------------------------------

def test_broadcast_appends_outbox():
    t = SimTransport(dm_node="DM")
    t.broadcast("plaza", "the goblin roars")
    assert len(t.outbox) == 1
    m = t.outbox[0]
    assert (m.kind, m.channel, m.sender, m.to) == ("channel", "plaza", "DM", None)


def test_send_dm_appends_outbox():
    t = SimTransport()
    t.send_dm("J1", "you have 15 gold")
    m = t.outbox[-1]
    assert m.kind == "dm" and m.to == "J1" and m.channel is None


def test_inject_and_receive_drains_in_order():
    t = SimTransport()
    t.inject(Message("J1", "channel", "plaza", None, "hola"))
    t.inject(Message("J2", "channel", "plaza", None, "buenas"))
    got = list(t.receive())
    assert [m.sender for m in got] == ["J1", "J2"]
    assert list(t.receive()) == []   # already drained


# --- REPL parsing (pure) ----------------------------------------------

def test_parse_player_channel():
    tag, msg = parse_line("J1 plaza hola a todos")
    assert tag == "player"
    assert (msg.kind, msg.channel, msg.text) == ("channel", "plaza", "hola a todos")


def test_parse_player_dm():
    tag, msg = parse_line("J1 dm /dm comprar espada", dm_node="DM")
    assert tag == "player"
    assert (msg.kind, msg.to, msg.text) == ("dm", "DM", "/dm comprar espada")


def test_parse_player_dm_target_is_case_insensitive():
    for target in ("dm", "DM", "Dm"):
        tag, msg = parse_line(f"J1 {target} crear Tipo")
        assert tag == "player" and msg.kind == "dm"


def test_parse_meta_quit_and_help():
    assert parse_line("!quit") == ("quit", None) and parse_line("!q") == ("quit", None)
    assert parse_line("!help") == ("help", None)


def test_parse_incomplete_is_error():
    tag, _ = parse_line("J1 plaza")           # missing text
    assert tag == "error"


def test_parse_unknown_meta_command_is_error():
    # the engine's own voice (!say, !dm) went with the routing REPL
    assert parse_line("!say plaza hi")[0] == "error"
    assert parse_line("!dm J1 hello")[0] == "error"


# --- telemetry: radio metadata as first-class columns ------------------

def test_link_fields_extracts_snr_rssi_and_hops():
    from mmmrpg.transport.meshtastic_transport import link_fields
    packet = {"rxSnr": 9.5, "rxRssi": -28, "hopStart": 3, "hopLimit": 1}
    assert link_fields(packet) == {"snr": 9.5, "rssi": -28, "hops": 2, "relay": ""}


def test_link_fields_blanks_what_the_firmware_omitted():
    from mmmrpg.transport.meshtastic_transport import link_fields
    # old firmware may omit hopStart: half a pair must not fake a hop count
    assert link_fields({"rxSnr": None, "hopLimit": 3}) == \
        {"snr": "", "rssi": "", "hops": "", "relay": ""}


def test_link_fields_names_the_relay_by_its_last_byte():
    """Playtest 2026-10-02: an ACK came back through another player's radio.
    The firmware only gives the relayer's last byte; we resolve it."""
    from mmmrpg.transport.meshtastic_transport import link_fields
    known = [0xdd10b8e6, 0x8f695fbc, 0x53370451]
    relayed = {"from": 0xdd10b8e6, "relayNode": 0xbc}
    assert link_fields(relayed, known)["relay"] == "!8f695fbc"
    direct = {"from": 0xdd10b8e6, "relayNode": 0xe6}
    assert link_fields(direct, known)["relay"] == ""
    assert link_fields({"from": 0xdd10b8e6, "relayNode": 0x77}, known)["relay"] == "?77"
    ambiguous = known + [0x09d64bbc]
    assert link_fields(relayed, ambiguous)["relay"] == "?bc"
    assert link_fields({"from": 0xdd10b8e6, "relayNode": 0}, known)["relay"] == ""


def test_telemetry_writes_the_link_columns(tmp_path):
    import csv

    from mmmrpg.transport.telemetry import Telemetry

    t = Telemetry(tmp_path / "t.csv")
    t.log("rx_chan", node="!aa", snr=9.5, rssi=-28, hops=2, text="hola")
    t.close()
    [row] = list(csv.DictReader(open(tmp_path / "t.csv", encoding="utf-8")))
    assert (row["snr"], row["rssi"], row["hops"]) == ("9.5", "-28", "2")


def test_telemetry_rotates_a_csv_with_an_old_header(tmp_path):
    """We append across sessions; after a schema change the old header would
    mislabel every new row. The old file is kept — it is playtest data."""
    from mmmrpg.transport.telemetry import FIELDS, Telemetry

    path = tmp_path / "t.csv"
    path.write_text("ts_iso,event\n2026-01-01,rx\n", encoding="utf-8")
    Telemetry(path).close()
    assert path.read_text(encoding="utf-8").startswith(",".join(FIELDS))
    assert "2026-01-01" in (tmp_path / "t.csv.old").read_text(encoding="utf-8")

    path.write_text("ts_iso,event\n2026-02-02,rx\n", encoding="utf-8")
    Telemetry(path).close()                    # a second change keeps the first .old
    assert "2026-01-01" in (tmp_path / "t.csv.old").read_text(encoding="utf-8")
    assert "2026-02-02" in (tmp_path / "t.csv.old1").read_text(encoding="utf-8")


# --- payload splitting: long text must never crash the node -------------

def test_the_engines_packet_budget_fits_the_radios_limit():
    """The engine sizes its packets by its own budget (it may not import the
    transport); this keeps that budget inside what the radio will carry."""
    from mmmrpg.engine.delivery import PACKET_BUDGET
    from mmmrpg.transport.meshtastic_transport import MAX_TEXT_BYTES
    assert PACKET_BUDGET <= MAX_TEXT_BYTES


def test_split_payload_passes_short_text_through():
    from mmmrpg.transport.meshtastic_transport import split_payload
    assert split_payload("hola") == ["hola"]


def test_split_payload_prefers_line_and_word_breaks():
    from mmmrpg.transport.meshtastic_transport import split_payload
    text = "línea uno con acentos áéíóú\n" * 12          # well over one packet
    chunks = split_payload(text)
    assert len(chunks) > 1
    assert all(len(c.encode("utf-8")) <= 180 for c in chunks)
    for c in chunks:                                     # broke at whitespace,
        assert not c.startswith(" ")                     # never mid-word
        assert "acentos" not in c or "áéíóú" in c or c.endswith("acentos")
    assert " ".join(chunks).split() == text.split()    # nothing lost (separators
    #                                                     are consumed at cut points)


def test_split_payload_never_cuts_inside_a_utf8_character():
    from mmmrpg.transport.meshtastic_transport import split_payload
    text = "ñ" * 400                                     # one giant word, 2 bytes each
    chunks = split_payload(text)
    assert all(len(c.encode("utf-8")) <= 180 for c in chunks)
    assert "".join(chunks) == text                       # decodable and complete


# --- the DM's NodeInfo announcement --------------------------------------

class _FakeIface:
    def __init__(self, user):
        self.user, self.sent = user, []

    def getMyUser(self):
        return self.user

    def sendData(self, data, **kw):
        self.sent.append((data, kw))


def _announcer(user):
    from mmmrpg.transport.meshtastic_transport import MeshtasticTransport
    t = object.__new__(MeshtasticTransport)
    t._iface, t.node, t.announce_slot, t.telemetry = _FakeIface(user), "!00000001", 1, None
    t._throttle = lambda: None
    t.log = print
    return t


def test_the_announcement_carries_the_radios_own_mac():
    """The firmware writes our own broadcast NodeInfo over its own NodeDB
    entry; a User without the MAC made the T-Beam pick a new node id on
    every boot (2026-09-26)."""
    from meshtastic.protobuf import mesh_pb2
    t = _announcer({"id": "!1c5f59f8", "longName": "GM_demo", "shortName": "GM",
                    "macaddr": "sLIcX1n4", "hwModel": "TBEAM", "role": "CLIENT",
                    "publicKey": "", "isUnmessagable": False})
    t.announce()
    (data, kw), = t._iface.sent
    user = mesh_pb2.User.FromString(data)
    assert user.macaddr.hex() == "b0b21c5f59f8"
    assert user.long_name == "GM_demo" and kw["channelIndex"] == 1


def test_no_announcement_without_a_mac():
    t = _announcer({"id": "!1c5f59f8", "longName": "GM_demo", "macaddr": "AAAAAAAA"})
    t.announce()
    assert t._iface.sent == []


def test_a_closed_transport_stops_listening():
    """Every reconnect swaps transports; the old one must not keep hearing."""
    from pubsub import pub
    from mmmrpg.transport.meshtastic_transport import MeshtasticTransport

    class _Iface:
        closed = False

        def close(self):
            self.closed = True

    t = object.__new__(MeshtasticTransport)
    t._iface = _Iface()
    pub.subscribe(t._on_receive, "meshtastic.receive")
    pub.subscribe(t._on_lost, "meshtastic.connection.lost")
    t.close()
    assert not pub.isSubscribed(t._on_receive, "meshtastic.receive")
    assert not pub.isSubscribed(t._on_lost, "meshtastic.connection.lost")
    assert t._iface.closed


# --- retrying through a radio's reboot ------------------------------------

def test_a_reboot_is_waited_out_and_the_job_retried(monkeypatch):
    import mmmrpg.transport.provision as prov
    monkeypatch.setattr(prov.time, "sleep", lambda s: None)
    calls, logs = [], []

    def flaky(n):
        calls.append(n)
        if n == 1:
            raise OSError("usb gone")               # the write rebooted it
        return "done"
    assert prov.retry_through_reboot(flaky, attempts=3, label="x", log=logs.append) == "done"
    assert calls == [1, 2] and "radio dropped" in logs[0]


def test_retrying_gives_up_after_the_last_attempt(monkeypatch):
    import mmmrpg.transport.provision as prov
    slept = []
    monkeypatch.setattr(prov.time, "sleep", slept.append)
    assert prov.retry_through_reboot(lambda n: None, attempts=3, label="x",
                                     log=lambda _: None, wait=7) is None
    assert slept == [7, 7]                           # no wait after the last attempt
