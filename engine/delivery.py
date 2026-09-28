"""Packaging replies for the air: fewer packets, whole option lists, order a
player can trust.

One host send is one burst. Per destination, the burst is packaged so that:

- **Consecutive texts share packets** when they fit (fewer transmissions =
  less airtime and fewer chances for the mesh to reorder them).
- **An option list is never split** (`Reply.block`) and goes LAST: the
  player reads everything that happened, then the question.
- **A DM burst that needs several packets is numbered** `[1/3] [2/3] [3/3]`:
  a DM lost and retried by the firmware can arrive after the next one, and the
  number is what lets the player notice (and `repetir` to recover).
  Channel broadcasts are not acknowledged/retried, so they keep their order
  and need no number.

The last packaged DM burst per player is remembered (in memory: a restart
losing it costs nothing) so `repetir` can resend it verbatim.
"""

from __future__ import annotations

from .message import split_text
from .reply import Reply
from .state import WorldState

# The single-packet budget: the firmware payload cap is ~237 bytes, but PKC
# encryption and protocol overhead eat into it. Content warnings use this
# number; the transport's safety-net split keeps its own copy
# (transport/meshtastic_transport.MAX_TEXT_BYTES), because the engine must
# not import the transport — change both together.
PACKET_BUDGET = 180
HEADER_RESERVE = len("[99/99] ".encode("utf-8"))


def pack(world: WorldState, replies: list[Reply]) -> list[Reply]:
    """Package one burst.

    Not pure: it also records each player's packaged DM burst in
    `world.last_burst` — what `repetir` resends — so the host must pack
    exactly what it sends, once."""
    out: list[Reply] = []
    groups: dict[tuple[str, str], list[Reply]] = {}
    for r in replies:
        if r.packed:
            out.append(r)                 # a resend: exactly as it went the first time
        else:
            groups.setdefault((r.kind, r.target), []).append(r)
    for (kind, target), group in groups.items():
        budget = PACKET_BUDGET - (HEADER_RESERVE if kind == "dm" else 0)
        packets = _fill(group, budget)
        if kind == "dm" and len(packets) > 1:
            packets = [f"[{i}/{len(packets)}] {p}" for i, p in enumerate(packets, 1)]
        if kind == "dm":
            world.last_burst[target] = packets
        out += [Reply(kind, target, p, packed=True) for p in packets]
    return out


def _fill(group: list[Reply], budget: int) -> list[str]:
    """Greedy packet filling, question last, blocks never cut."""
    ordered = [r for r in group if not r.block] + [r for r in group if r.block]
    packets: list[str] = []
    current = ""
    for r in ordered:
        pieces = [r.text] if r.block else split_text(r.text, budget)
        for piece in pieces:
            if not current:
                current = piece
            elif _size(current + "\n" + piece) <= budget:
                current += "\n" + piece
            else:
                packets.append(current)
                current = piece
    if current:
        packets.append(current)
    return packets


def _size(text: str) -> int:
    return len(text.encode("utf-8"))
