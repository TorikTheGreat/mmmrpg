from transport.base import Message
from transport.sim import SimTransport, parse_line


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


def test_parse_meta_say():
    assert parse_line("!say plaza the dragon wakes") == ("say", "plaza", "the dragon wakes")


def test_parse_meta_dm():
    assert parse_line("!dm J1 you have 15 gold") == ("dm", "J1", "you have 15 gold")


def test_parse_incomplete_is_error():
    tag, _ = parse_line("J1 plaza")           # missing text
    assert tag == "error"
    tag2, _ = parse_line("!say plaza")        # missing text
    assert tag2 == "error"


def test_parse_unknown_meta_command_is_error():
    # a token that merely shares the '!say'/'!dm' prefix must not be misrouted
    assert parse_line("!sayonara plaza hi")[0] == "error"
    assert parse_line("!dmg J1 hello")[0] == "error"
