"""Packaging replies for the air (engine/delivery.py) — from the 2026-09-24
radio playtest: a 4-DM burst whose order the player couldn't trust, and an
option list split across two packets."""

from engine import delivery
from engine.reply import Reply


class _World:
    def __init__(self):
        self.last_burst = {}


def _texts(replies, kind="dm", target="J1"):
    return [r.text for r in replies if r.kind == kind and r.target == target]


def test_consecutive_dms_share_one_packet_when_they_fit():
    w = _World()
    out = delivery.pack(w, [Reply("dm", "J1", "Compras Poción."),
                            Reply("dm", "J1", "Primeros pasos. Ahora: vuelve.")])
    assert _texts(out) == ["Compras Poción.\nPrimeros pasos. Ahora: vuelve."]


def test_a_burst_needing_several_packets_is_numbered():
    w = _World()
    long = "x" * 120
    out = delivery.pack(w, [Reply("dm", "J1", long), Reply("dm", "J1", long),
                            Reply("dm", "J1", long)])
    texts = _texts(out)
    assert [t[:6] for t in texts] == ["[1/3] ", "[2/3] ", "[3/3] "]
    assert all(len(t.encode()) <= delivery.PACKET_BUDGET for t in texts)


def test_the_option_block_is_never_split_and_goes_last():
    """Marco: 'el jugador vio todas las opciones o no vio ninguna'. And the
    quest line that arrived AFTER the question in the tutorial now precedes it."""
    w = _World()
    options = "\n".join(f"{i}) opción número {i} bastante larga" for i in range(1, 5))
    out = delivery.pack(w, [
        Reply("dm", "J1", "Mira, la pregonera: " + "y " * 60),   # long narrative
        Reply("dm", "J1", options, block=True),
        Reply("dm", "J1", "Primeros pasos. Ahora: ve a la tienda."),
    ])
    texts = _texts(out)
    assert sum(options in t for t in texts) == 1         # whole, in exactly one packet
    assert options in texts[-1]                          # the question comes last


def test_the_quest_update_precedes_the_question():
    w = _World()
    out = delivery.pack(w, [
        Reply("dm", "J1", "«Primera lección: moverse.»"),
        Reply("dm", "J1", "1) Te escucho", block=True),
        Reply("dm", "J1", "Primeros pasos. Ahora: ve a la tienda."),
    ])
    (packet,) = _texts(out)                              # fits: one packet
    assert packet.index("Primeros pasos") < packet.index("1) Te escucho")


def test_channel_lines_fuse_but_are_never_numbered():
    w = _World()
    out = delivery.pack(w, [Reply("channel", "patio", "a" * 100),
                            Reply("channel", "patio", "b" * 100)])
    texts = _texts(out, kind="channel", target="patio")
    assert len(texts) == 2 and not texts[0].startswith("[")


def test_the_last_dm_burst_is_remembered_and_resends_verbatim():
    w = _World()
    delivery.pack(w, [Reply("dm", "J1", "hola")])
    assert w.last_burst["J1"] == ["hola"]
    resend = [Reply("dm", "J1", p, packed=True) for p in w.last_burst["J1"]]
    out = delivery.pack(w, resend)
    assert _texts(out) == ["hola"]                       # untouched, not re-numbered


def test_split_text_never_cuts_inside_a_character():
    text = "ñ" * 200                                     # 2 bytes each
    pieces = delivery.split_text(text, 51)
    assert "".join(pieces) == text
    assert all(len(p.encode()) <= 51 for p in pieces)
