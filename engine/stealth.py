"""Stealth: the awareness layer, soft by design.

`colarse` is `ir` with the arrival unannounced. Presence-as-authorization is
untouched — the sneaker IS in the room and may act; stealth only decides WHO
WAS TOLD. Each present entity (players, monsters, NPCs — Marco's call) rolls
perception against the sneaker's stealth: house-style percentile, noticed
when roll <= 50 + perception - stealth, unclamped so extreme builds are
deterministic. One seeded draw per observer, no re-rolls in v1 — you stay
hidden until you act in public or get hit.

Who noticed, learns by the cheapest true channel: players get a personal DM
(the N-unicasts airtime cost the design accepts for stealth); an NPC's
noticing leaves a mark the content can read — the engine raises
`visto_por.<npc_id>` on the sneaker, one more event function in the flag
catalogue; and a monster that notices you DISCOVERS you outright, on the
channel. That last one is forced by the medium: a monster keeping your
secret would need a fight whose turn announcements somehow skip you —
"hidden from players but in the public turn order" cannot exist when the
channel is the shared truth. So the combat invariant stays simple: hidden
means out of the order entirely, and nothing in the order is hidden.
"""

from __future__ import annotations

from . import vocab_es as vocab
from .reply import Reply
from .state import Character, WorldState


def noticed(world: WorldState, sneaker: Character, perception: int) -> bool:
    """One observer's opposed roll against the sneaker."""
    return world.stealth_roll(100) <= 50 + perception - sneaker.stealth


def sneak_in(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Resolve a stealthy arrival: roll every present observer, record who
    knows, and tell only them. Called by `colarse` after the move itself."""
    char.sneaking = True
    char.noticed_by = set()

    # Monsters first: one of them noticing blows the whole attempt, publicly
    # (see the module docstring), so nobody else needs to roll. Resolved
    # through the sneaker's OWN adventure — room ids are local to each bundle,
    # so a bare room-id lookup could find some other adventure's creatures.
    inst = world.running.get(char.adventure) if char.adventure else None
    if inst is not None:
        for monster in inst.monsters.values():
            if monster.location != char.location or not monster.alive:
                continue
            if noticed(world, char, monster.perception):
                char.drop_stealth()
                return [Reply("channel", char.location, vocab.SNEAK_SPOTTED.format(
                    watcher=monster.name, name=char.name))]

    replies: list[Reply] = []
    for other_node, other in sorted(world.characters.items()):
        if other_node == node or other.location != char.location or not other.alive:
            continue
        if noticed(world, char, other.perception):
            char.noticed_by.add(other_node)
            replies.append(Reply("dm", other_node,
                                 vocab.SNEAK_NOTICED.format(name=char.name)))
    for npc in world.npcs_for(char):
        if noticed(world, char, npc.perception):
            char.noticed_by.add(npc.id)
            char.flags.add(f"visto_por.{npc.id}")
            # The mark is silent here: the NPC saw you — whether you find out
            # is for the content to reveal (a pointed line next time you talk).
    return replies


def reveal(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Step out of hiding (acting in public, being hit, or moving openly).

    The room's channel learns you were there all along; whoever already knew
    is not told twice — this is the one broadcast stealth was postponing."""
    if not char.sneaking:
        return []
    char.drop_stealth()
    if not char.location:
        return []
    return [Reply("channel", char.location, vocab.SNEAK_REVEALED.format(name=char.name))]


def visible_to(viewer_node: str, other: Character, other_node: str) -> bool:
    """Whether the viewer knows `other` is in the room (for `mirar`)."""
    return (not other.sneaking) or viewer_node in other.noticed_by \
        or viewer_node == other_node
