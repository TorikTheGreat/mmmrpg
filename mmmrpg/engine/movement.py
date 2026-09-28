"""Moving between rooms — every way a character changes room passes here.

`ir` (open, and an escape attempt mid-fight), `colarse` (the arrival goes
unannounced), a dialogue's `move_to`, a door into an adventure and walking
out of one all share the same gates (the content's cage, `trapped.*`; no
slipping out of a melee) and the same public trace (the room left sees you
go, the room reached sees you arrive, a fight there takes you in). Written
once, so a new way to move can't forget the cage.
"""

from __future__ import annotations

from . import combat, interaction, names, render, reserved_flags, stealth, vocab
from .reply import Reply
from .state import Character, WorldState


def is_trapped(char: Character) -> bool:
    """Whether a content shackle pins this character: any `trapped.*` flag
    blocks ALL movement until content clears it (a cell, a hunter's net, a
    paralysis — the engine doesn't know which; the flag is the cage and
    `clear_flags` is the key)."""
    return any(f.startswith(reserved_flags.TRAPPED) for f in char.flags)


def blocked(world: WorldState, node: str, char: Character, *,
            in_fight: str | None = None) -> list[Reply]:
    """Why this character can't leave the room right now ([] if they can):
    the cage, or a fight they're in (`in_fight` words the refusal; leaving a
    melee any other way than `ir`'s priced escape would keep them in this
    room's turn order from another room)."""
    if is_trapped(char):
        return [Reply("dm", node, vocab.CANT_MOVE_TRAPPED)]
    if combat.fight_of(world, node, char) is not None:
        return [Reply("dm", node, in_fight or vocab.CANT_MOVE_IN_COMBAT)]
    return []


def announce_move(char: Character, origin: str, dest: str) -> list[Reply]:
    """The public trace of walking openly: the room left, the room reached."""
    replies = [Reply("channel", origin, vocab.LEAVES.format(name=char.name))] if origin else []
    return replies + [Reply("channel", dest, vocab.ARRIVES.format(name=char.name))]


def settle_in(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Arriving openly: a fight under way takes you in, and you see the room."""
    return (combat.join_if_fighting(world, node, char)
            + [Reply("dm", node, render.look_text(world, node, char))])


def go(world: WorldState, node: str, char: Character, query: str, now: float) -> list[Reply]:
    """`ir <lugar>`: walk there openly. Out of a fight it is an escape
    attempt — your turn, one roll, and the try costs the turn either way."""
    dest, refusal = _destination(world, node, char, query)
    if dest is None:
        return refusal
    replies: list[Reply] = []
    if combat.fight_of(world, node, char) is not None:
        fled, flee_replies = combat.attempt_flee(world, node, char, now)
        replies += flee_replies
        if not fled:
            return replies
    origin = char.location
    replies += stealth.reveal(world, node, char)   # walking openly ends hiding
    char.location = dest
    replies += announce_move(char, origin, dest)
    replies += interaction.cancel_if_left(world, node, char)   # you can't talk from another room
    return replies + settle_in(world, node, char)


def sneak(world: WorldState, node: str, char: Character, query: str, now: float) -> list[Reply]:
    """`colarse <lugar>`: move without announcing the arrival. The DEPARTURE
    is still public (the room you leave saw you go, it just doesn't know
    where to); who learns of the arrival is decided by perception rolls, one
    DM each (the airtime price of secrecy). Never out of a melee: escaping
    is `ir`'s open, priced attempt."""
    if combat.fight_of(world, node, char) is not None:
        return [Reply("dm", node, vocab.CANT_MOVE_IN_COMBAT)]
    dest, refusal = _destination(world, node, char, query)
    if dest is None:
        return refusal
    origin = char.location
    replies: list[Reply] = []
    if origin and not char.sneaking:
        replies.append(Reply("channel", origin, vocab.LEAVES.format(name=char.name)))
    char.location = dest
    replies += interaction.cancel_if_left(world, node, char)
    sneak_replies, pouncer = stealth.sneak_in(world, node, char)
    replies += sneak_replies
    if pouncer is not None:                 # caught by an "attack" creature
        replies += combat.pounce(world, node, char, pouncer, now)
    elif char.sneaking:    # unnoticed (or quiet watchers only): stays out of any fight
        replies.append(Reply("dm", node, vocab.SNEAK_OK.format(
            location=render.loc_ref(world, dest))))
    else:                  # somebody shouted: the entrance was public after all
        replies += combat.join_if_fighting(world, node, char)
    if char.alive:         # the pounce may have been the last thing they saw
        replies.append(Reply("dm", node, render.look_text(world, node, char)))
    return replies


def relocate(world: WorldState, node: str, char: Character, dest: str) -> list[Reply]:
    """A choice's `move_to`: walk the chooser there, openly — announced like
    `ir`, the destination's fight joined, the new room shown. Only to a room
    that is live for them now (an adventure's current chapter, or the world)."""
    if dest not in world.locations_for(char) or dest == char.location:
        return []
    refusal = blocked(world, node, char)
    if refusal:
        return refusal
    origin = char.location
    char.location = dest
    char.drop_stealth()
    return announce_move(char, origin, dest) + settle_in(world, node, char)


def _destination(world: WorldState, node: str, char: Character,
                 query: str) -> tuple[str | None, list[Reply]]:
    """Where `ir`/`colarse` is headed, or (None, the refusal): not while
    caged, only a live room, and not the one you're in."""
    if is_trapped(char):
        return None, [Reply("dm", node, vocab.CANT_MOVE_TRAPPED)]
    active = world.locations_for(char)
    dest = names.find(query, [(loc, render.loc_name(world, loc)) for loc in active])
    if dest is None:
        return None, [Reply("dm", node,
                            vocab.CANT_GO.format(place=query, options=", ".join(active)))]
    if dest == char.location:
        return None, [Reply("dm", node,
                            vocab.ALREADY_HERE.format(place=render.loc_name(world, dest)))]
    return dest, []
