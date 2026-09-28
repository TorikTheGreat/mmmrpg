"""Canonical physical-channel layout for the MMMRPG mesh.

Single source of truth for which radio slot serves which role, shared by the
host, the provisioning script and the front-ends, so the layout can never
drift between them. The game rides a small pool of private *secondary*
channels; slot 0 (LongFast / primary) is never used for game traffic.

Slots are assigned by role: the world keeps its slots, a settlement has its
own, and the adventure slots are recycled as its chapters advance
(host.channel_plan joins these slots to the rooms).
"""

import base64
import string
import sys

# --- the slot layout ---------------------------------------------------------
# Slot 0 is the primary (LongFast) and NEVER carries game traffic, so the seven
# secondary slots are spent by role. The budget is exact: 3 + 2 + 1 + 1 = 7.
PRIMARY_SLOT = 0
# The persistent world; its first slot is the guaranteed public entry channel.
WORLD_SLOTS = [1, 2, 3]
# An instanced adventure's rooms, recycled as its chapters advance.
ADVENTURE_SLOTS = [4, 5]
# The DM-side pool for founded settlements' rooms; grows to a second radio
# when playtests outgrow it.
SETTLEMENT_SLOTS = [6]
# The DM's slot for a game-present secret channel (hidden rooms, NPC
# whispers). Reserved, not for settlements: borrowing it was rejected by Marco.
WILDCARD_SLOT = 7
# Where the DM announces its identity (NodeInfo), so a new radio learns its
# key without anything going out on slot 0. DMs themselves ride PKC, not this
# channel's key.
ANNOUNCE_SLOT = WORLD_SLOTS[0]

SEND_GAP = 3.0          # min seconds between our transmissions (airtime courtesy)

# --- readable pre-shared keys for channels that are public by design ---------
B64_ALPHABET = string.ascii_uppercase + string.ascii_lowercase + string.digits + "+/"
_CANONICAL_TAIL = "AQgw"   # a 16-byte key's last base64 char must have its low 4 bits clear
_PSK_BODY_LEN = 21         # 21 free chars + 1 canonical tail char + "==" decodes to 16 bytes


def allocate(locations, slots: list[int]) -> dict[str, int]:
    """Map locations onto a pool of physical slots, in order.

    Locations past the end of the pool get no channel: `broadcast` drops their
    traffic, so the caller is expected to warn rather than let a room go silently
    unreachable.
    """
    return {loc: slots[i] for i, loc in enumerate(locations) if i < len(slots)}


def warn_unallocated(what: str, rooms, pool: list[int], *, out=None) -> None:
    """`allocate` drops rooms past the pool; say so instead of shipping a
    node that is silently deaf in those rooms."""
    rooms = list(rooms)
    if len(rooms) > len(pool):
        print(f"WARNING: {what} has {len(rooms)} rooms but only {len(pool)} channels; "
              f"{rooms[len(pool):]} get none and their traffic will be dropped",
              file=out or sys.stderr)


def readable_psk(phrase: str) -> str:
    """Build a *readable* 16-byte (AES128) pre-shared key from a human phrase.

    A channel key is just base64, and base64's alphabet is `A-Z a-z 0-9 + /` — so a
    phrase written in that alphabet **is already a valid key** and can be typed
    straight into the stock app, with no encoding step. Characters outside the
    alphabet (spaces, `_`, `-`, accents) are dropped, and the result is padded or
    truncated to 22 characters whose last one keeps the encoding canonical, so every
    client displays exactly the string that was published.

        readable_psk("criptaDelGoblin")  ->  "criptaDelGoblinAAAAAAA=="

    Deliberately low-entropy: only for channels that are **public by design** (world,
    adventure), where being guessable is the point — a newcomer who learns the phrase
    can join. Never for settlement/secret channels: their whole value is that the key
    cannot be guessed, only received, so those use a random 32-byte key.
    """
    kept = "".join(c for c in phrase if c in B64_ALPHABET)
    if not kept:
        raise ValueError("the phrase has no base64-alphabet characters (A-Z a-z 0-9 + /)")
    if len(kept) > _PSK_BODY_LEN + 1:
        raise ValueError(
            f"phrase is too long: {len(kept)} usable characters, at most {_PSK_BODY_LEN + 1} fit. "
            f"Truncating silently would let two different phrases sharing a prefix collide into "
            f"the same key — pick a shorter one.")
    body = (kept + "A" * _PSK_BODY_LEN)[:_PSK_BODY_LEN]
    tail = kept[_PSK_BODY_LEN] if len(kept) > _PSK_BODY_LEN else "A"
    if tail not in _CANONICAL_TAIL:
        tail = "A"
    psk = f"{body}{tail}=="
    raw = base64.b64decode(psk, validate=True)
    assert len(raw) == 16 and base64.b64encode(raw).decode() == psk, psk
    return psk
