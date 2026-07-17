"""Story-graph evaluation: chapter transitions.

After a command changes the world, the current chapter's edges are checked;
the first edge whose conditions all hold fires, moving the party to the next
chapter (recycling its locations/channels). Conditions are a tiny DSL
evaluated against the live world state.

Supported conditions:
  monster_dead.<id>    the monster with that id is dead
  party_at.<location>  at least one live player is in that location
  party_defeated       no living character remains

Any other condition string is treated as false (it never fires), so content
may carry aspirational edges the engine doesn't yet know how to evaluate.
"""

from __future__ import annotations

from . import render
from .model import Edge
from .reply import Reply
from .state import WorldState


def advance_story(world: WorldState) -> list[Reply]:
    """Fire any ready chapter transitions (chained), returning what to announce."""
    replies: list[Reply] = []
    for _ in range(len(world.campaign.chapters) + 1):    # bound against content cycles
        chapter = world.campaign.chapters[world.current_chapter]
        edge = next((e for e in chapter.paths if _edge_ready(world, e)), None)
        if edge is None:
            break
        replies += _enter_chapter(world, edge.to)
    return replies


def _edge_ready(world: WorldState, edge: Edge) -> bool:
    return all(_condition_met(world, c) for c in edge.conditions)


def _condition_met(world: WorldState, cond: str) -> bool:
    verb, _, arg = cond.partition(".")
    if verb == "monster_dead":
        monster = world.monsters.get(arg)
        return monster is not None and not monster.alive
    if verb == "party_at":
        return any(c.alive and c.location == arg for c in world.characters.values())
    if verb == "party_defeated":
        return bool(world.characters) and all(not c.alive for c in world.characters.values())
    return False


def _enter_chapter(world: WorldState, target: str) -> list[Reply]:
    """Move to `target`, recycle combats, relocate the living party, and announce
    the new chapter — to *every* player, so a total-party defeat is still seen."""
    world.current_chapter = target
    world.combats.clear()                    # old fights don't carry across chapters
    chapter = world.campaign.chapters[target]
    banner = f"{chapter.title}: {chapter.description}"
    dest = chapter.locations[0] if chapter.locations else None

    if dest is None:
        # A terminal chapter (an ending): announce to everyone, no relocation.
        return [Reply("dm", node, banner) for node in world.characters]

    # Relocate the whole living party first, so each player's "who's here" is
    # consistent when we render their context.
    for char in world.characters.values():
        if char.alive:
            char.location = dest

    replies = [Reply("channel", dest, banner)]          # scene-set on the new channel
    for node, char in world.characters.items():
        if char.alive:
            replies.append(Reply("dm", node, render.look_text(world, char)))
    return replies
