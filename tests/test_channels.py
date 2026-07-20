"""Readable pre-shared keys for channels that are public by design.

A base64 string *is* the key, so a phrase written in the base64 alphabet can be
published on a bulletin board and typed straight into the stock app.
"""

import base64

import pytest

from transport import channels
from transport.channels import allocate, readable_psk


# --- fixed-role slot layout -------------------------------------------------

def test_the_seven_secondary_slots_are_spent_exactly_once():
    slots = (channels.WORLD_CHANNELS + channels.ADVENTURE_CHANNELS
             + [channels.SETTLEMENT_CHANNEL, channels.WILDCARD_CHANNEL])
    assert sorted(slots) == [1, 2, 3, 4, 5, 6, 7]      # no gaps, no overlap, no slack
    assert 0 not in slots                              # slot 0 is LongFast: never game traffic


def test_allocate_maps_locations_onto_the_pool_in_order():
    assert allocate(["plaza", "tienda", "taberna"], channels.WORLD_CHANNELS) == {
        "plaza": 1, "tienda": 2, "taberna": 3}


def test_allocate_leaves_locations_past_the_pool_unmapped():
    got = allocate(["a", "b", "c"], channels.ADVENTURE_CHANNELS)   # only two adventure slots
    assert got == {"a": 4, "b": 5} and "c" not in got


# --- readable pre-shared keys ----------------------------------------------


def _decode(psk: str) -> bytes:
    return base64.b64decode(psk, validate=True)


def test_readable_psk_is_a_valid_canonical_aes128_key():
    psk = readable_psk("criptaDelGoblin")
    raw = _decode(psk)
    assert len(raw) == 16                                   # AES128
    assert base64.b64encode(raw).decode() == psk            # canonical: every client shows this exact string
    assert psk.startswith("criptaDelGoblin")                # ...and it still reads as words


def test_characters_outside_the_base64_alphabet_are_dropped():
    # '_', '-' and spaces are not base64 characters, so they cannot survive
    assert readable_psk("cripta_del goblin") == readable_psk("criptadelgoblin")


def test_an_over_long_phrase_is_rejected_rather_than_truncated():
    """Silent truncation would let two phrases sharing a prefix collide into one
    key — two campaigns could end up on the same channel without noticing."""
    with pytest.raises(ValueError, match="too long"):
        readable_psk("a" * 40)


def test_phrases_sharing_a_prefix_get_different_keys():
    assert readable_psk("criptaDelGoblin") != readable_psk("criptaDelGoblinDos")


def test_a_phrase_with_no_usable_characters_is_rejected():
    with pytest.raises(ValueError):
        readable_psk("___ --- ¡¿!")
