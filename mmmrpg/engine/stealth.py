"""Stealth: the awareness layer, soft by design.

`colarse` is `ir` with the arrival unannounced. Presence-as-authorization is
untouched — the sneaker IS in the room and may act; stealth only decides WHO
WAS TOLD. Each present entity (players, monsters, NPCs — Marco's call) rolls
perception against the sneaker's stealth: house-style percentile, noticed
when roll <= 50 + perception - stealth, unclamped so extreme builds are
deterministic. One seeded draw per observer as you slip in, never re-rolled
— you stay hidden until you act in public or get hit.

Who noticed, learns by the cheapest true channel: players get a personal DM
(the N-unicasts airtime cost the design accepts for stealth). Monsters and
NPCs react per their content-declared `on_noticing` (Marco's design — the
reaction is vocabulary, like `on_death`): "quiet" keeps your secret (people
remember, and the flag is the memory), "shout" discovers you publicly on
the channel, "attack" (monsters only) pounces — public discovery plus the
free surprise strike, the player's ambush mirrored back. Every noticing
entity, whatever its reaction, leaves `seen_by.<id>` on the sneaker: one
uniform event function the content can read.

The combat invariant survives every reaction: awareness that stays private
stays NARRATIVE (a flag, never a turn) — "hidden from players but in the
public turn order" cannot exist when the channel is the shared truth — so
hidden still means out of the order entirely, and whoever acts on noticing
you reveals you first, publicly, before any mechanics touch you.
"""

from __future__ import annotations

from . import reserved_flags, vocab
from .model import NOTICING_ATTACK, NOTICING_QUIET, NOTICING_SHOUT
from .reply import Reply
from .state import AdventureInstance, Character, WorldState


def opposed_check(d100: int, yours: int, theirs: int) -> bool:
    """The house opposed roll, shared by every contest of two stats (being
    noticed, fleeing, a parley's check): the d100 succeeds at or under
    50 + yours - theirs. Unclamped, so an extreme build is a certainty."""
    return d100 <= 50 + yours - theirs


def noticed(world: WorldState, sneaker: Character, perception: int) -> bool:
    """One observer's opposed roll against the sneaker (whose stealth counts
    what they wear, like every stat read)."""
    return opposed_check(world.stealth_roll(100), perception,
                         world.stat_of(sneaker, "stealth"))


def sneak_in(world: WorldState, node: str, char: Character) -> tuple[list[Reply], str | None]:
    """Resolve a stealthy arrival: roll every present observer, record who
    knows, and react per each observer's `on_noticing`. Called by `colarse`
    after the move itself.

    Returns (replies, pouncer): `pouncer` is the id of a monster whose
    reaction is "attack" — the caller (movement.sneak) hands it to the combat
    module, because combat imports this one and the pounce needs the turn
    machine."""
    char.sneaking = True
    char.noticed_by = set()

    # Monsters first: a shout or a pounce blows the whole attempt publicly,
    # so nobody else would need to roll. Resolved through the sneaker's OWN
    # adventure — room ids are local to each bundle, so a bare room-id lookup
    # could find some other adventure's creatures.
    inst = world.instance_for(char)
    if inst is not None:
        for monster in inst.monsters.values():
            if monster.location != char.location or not monster.alive:
                continue
            if not noticed(world, char, monster.perception):
                continue
            char.flags.add(reserved_flags.SEEN_BY + monster.id)
            if monster.on_noticing == NOTICING_QUIET:
                char.noticed_by.add(monster.id)   # it knows; it keeps it narrative
                continue
            pounce = monster.on_noticing == NOTICING_ATTACK
            return ([_discovered(world, char, inst, monster.name, pounce=pounce)],
                    monster.id if pounce else None)

    replies: list[Reply] = []
    for other_node, other in sorted(world.characters.items()):
        if other_node == node or other.location != char.location or not other.alive:
            continue
        if noticed(world, char, world.stat_of(other, "perception")):
            char.noticed_by.add(other_node)
            replies.append(Reply("dm", other_node,
                                 vocab.SNEAK_NOTICED.format(name=char.name)))
    for npc in world.npcs_for(char):
        if not noticed(world, char, npc.perception):
            continue
        char.flags.add(reserved_flags.SEEN_BY + npc.id)
        if npc.on_noticing == NOTICING_SHOUT:     # a guard raises the alarm
            # The public shout supersedes any queued private notices: on a
            # bandwidth-starved mesh we never spend unicasts on what the
            # whole room is about to hear anyway.
            return ([_discovered(world, char, inst, npc.name)], None)
        char.noticed_by.add(npc.id)
        # Quiet (the default): the NPC saw you and says nothing — whether you
        # find out is for the content to reveal (a pointed line next time).
    return (replies, None)


def _discovered(world: WorldState, char: Character, inst: AdventureInstance | None,
                watcher_name: str,
                *, pounce: bool = False) -> Reply:
    """The public-discovery ceremony, in one place: stop hiding, everyone
    present learns (their seen_by marks), and the room hears about it."""
    char.drop_stealth()
    _seen_by_everyone(world, char, inst)
    text = vocab.SNEAK_POUNCED if pounce else vocab.SNEAK_SPOTTED
    return Reply("channel", char.location, text.format(watcher=watcher_name,
                                                       name=char.name))


def _seen_by_everyone(world: WorldState, char: Character,
                      inst: AdventureInstance | None) -> None:
    """A shout (or a pounce) is heard by the whole room: every present
    monster and NPC learns you were sneaking, not just the one that caught
    you — so ALL of them leave their `seen_by` mark (Marco's rule). The
    content inherits the full memory; what anyone does with it is content."""
    if inst is not None:
        for monster in inst.monsters.values():
            if monster.location == char.location and monster.alive:
                char.flags.add(reserved_flags.SEEN_BY + monster.id)
    for npc in world.npcs_for(char):
        char.flags.add(reserved_flags.SEEN_BY + npc.id)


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


def visible_to(viewer_node: str, other_node: str, other: Character) -> bool:
    """Whether the viewer knows `other` is in the room (for `mirar`)."""
    return (not other.sneaking) or viewer_node in other.noticed_by \
        or viewer_node == other_node
