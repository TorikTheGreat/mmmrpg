"""Packaging replies for the air (mmmrpg/engine/delivery.py) — from the 2026-09-24
radio playtest: a 4-DM burst whose order the player couldn't trust, and an
option list split across two packets. Also the packing edges (numbering,
exact fits, word-boundary cuts, verbatim resends) and the Reply invariants."""

from mmmrpg.engine import delivery
from mmmrpg.engine.reply import Reply
from mmmrpg.engine.delivery import PACKET_BUDGET, pack
from mmmrpg.engine.message import split_text
import pytest


class _World:
    def __init__(self):
        self.last_burst = {}


def _sent_to(replies, kind="dm", target="J1"):
    return [r.text for r in replies if r.kind == kind and r.target == target]


def test_consecutive_dms_share_one_packet_when_they_fit():
    w = _World()
    out = delivery.pack(w, [Reply("dm", "J1", "Compras Poción."),
                            Reply("dm", "J1", "Primeros pasos. Ahora: vuelve.")])
    assert _sent_to(out) == ["Compras Poción.\nPrimeros pasos. Ahora: vuelve."]


def test_a_burst_needing_several_packets_is_numbered():
    w = _World()
    long = "x" * 120
    out = delivery.pack(w, [Reply("dm", "J1", long), Reply("dm", "J1", long),
                            Reply("dm", "J1", long)])
    texts = _sent_to(out)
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
    texts = _sent_to(out)
    assert sum(options in t for t in texts) == 1         # whole, in exactly one packet
    assert options in texts[-1]                          # the question comes last


def test_the_quest_update_precedes_the_question():
    w = _World()
    out = delivery.pack(w, [
        Reply("dm", "J1", "«Primera lección: moverse.»"),
        Reply("dm", "J1", "1) Te escucho", block=True),
        Reply("dm", "J1", "Primeros pasos. Ahora: ve a la tienda."),
    ])
    (packet,) = _sent_to(out)                              # fits: one packet
    assert packet.index("Primeros pasos") < packet.index("1) Te escucho")


def test_channel_lines_fuse_but_are_never_numbered():
    w = _World()
    out = delivery.pack(w, [Reply("channel", "patio", "a" * 100),
                            Reply("channel", "patio", "b" * 100)])
    texts = _sent_to(out, kind="channel", target="patio")
    assert len(texts) == 2 and not texts[0].startswith("[")


def test_the_last_dm_burst_is_remembered_and_resends_verbatim():
    w = _World()
    delivery.pack(w, [Reply("dm", "J1", "hola")])
    assert w.last_burst["J1"] == ["hola"]
    resend = [Reply("dm", "J1", p, packed=True) for p in w.last_burst["J1"]]
    out = delivery.pack(w, resend)
    assert _sent_to(out) == ["hola"]                       # untouched, not re-numbered


def test_split_text_never_cuts_inside_a_character():
    text = "ñ" * 200                                     # 2 bytes each
    pieces = split_text(text, 51)
    assert "".join(pieces) == text
    assert all(len(p.encode()) <= 51 for p in pieces)


# --- packing edges -------------------------------------------------------------

def test_exactly_two_dm_packets_are_numbered():
    w = _World()
    out = pack(w, [Reply("dm", "J1", "a" * 120), Reply("dm", "J1", "b" * 120)])
    assert [r.text[:6] for r in out] == ["[1/2] ", "[2/2] "]


def test_numbered_dm_packets_still_fit_the_budget():
    w = _World()
    long = " ".join(["palabra"] * 120)
    for r in pack(w, [Reply("dm", "J1", long)]):
        assert len(r.text.encode()) <= PACKET_BUDGET


def test_an_option_block_is_never_cut():
    w = _World()
    block = "\n".join(f"{n}) " + "x" * 40 for n in range(1, 6))    # > budget
    out = pack(w, [Reply("channel", "plaza", block, block=True)])
    assert [r.text for r in out] == [block]


def test_texts_that_exactly_fill_a_packet_share_it():
    w = _World()
    a, b = "a" * 100, "b" * (PACKET_BUDGET - 101)
    out = pack(w, [Reply("channel", "plaza", a), Reply("channel", "plaza", b)])
    assert [r.text for r in out] == [a + "\n" + b]


def test_a_long_line_is_cut_between_words():
    text = " ".join(f"w{n:03d}" for n in range(80))
    pieces = split_text(text, 47)          # not a multiple of a word: must back off
    assert len(pieces) > 1
    assert " ".join(pieces) == text


def test_a_resend_goes_out_exactly_as_it_was():
    w = _World()
    resend = [Reply("dm", "J1", "[1/2] x", packed=True), Reply("dm", "J1", "[2/2] y", packed=True)]
    assert [r.text for r in pack(w, resend)] == ["[1/2] x", "[2/2] y"]


# --- a reply is well formed from birth -------------------------------------------

@pytest.mark.parametrize("kind, target, text", [
    ("DM", "J1", "x"), (None, "J1", "x"), ("dm", "", "x"), ("dm", None, "x"),
    ("channel", "plaza", None),
])
def test_a_malformed_reply_is_refused_at_birth(kind, target, text):
    with pytest.raises(ValueError):
        Reply(kind, target, text)
