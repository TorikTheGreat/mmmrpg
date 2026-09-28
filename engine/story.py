"""Story-graph evaluation: chapter transitions inside a running adventure.

Only adventures have a graph — the world is a flat, persistent map that never
transitions. After a command changes the state, each running adventure checks
its current chapter's edges; the first edge whose conditions all hold fires,
moving that adventure (and only its members) to the next chapter.

Edge conditions are deliberately minimal — two verbs, and their negation:

    flag.<name>     that flag is raised on this adventure's instance
    world.<name>    that flag is raised on the persistent world
    not.<cond>      the negation of either

Everything the engine *knows* mechanically (a creature died, everyone is down)
is turned into a flag the **content named** (`on_death`, `on_all_down`). That
inversion is the point: the engine never decides what a chapter is *about*, so
an adventure can end in a battle, a conversation, a timer or anything else its
designer invents. An unrecognised condition is false and simply never fires, so
content may carry aspirational edges the engine cannot evaluate yet.

The reverse direction also exists: a chapter's `set_world_flags` marks the
persistent world when the chapter is entered — how an adventure's outcome
becomes part of the overarching, emergent story (and what quests/NPCs read).
"""

from __future__ import annotations

from . import conditions, render, vocab
from .model import Edge
from .reply import Reply
from .state import AdventureInstance, WorldState, monsters_for_chapter


def advance_story(world: WorldState) -> list[Reply]:
    """Fire any ready transitions in every running adventure."""
    replies: list[Reply] = []
    for inst in list(world.running.values()):
        replies += _advance_instance(world, inst)
    return replies


def _advance_instance(world: WorldState, inst: AdventureInstance) -> list[Reply]:
    """Fire every ready edge of one adventure, chaining transitions until the
    graph settles (bounded: content may declare cycles, the engine won't spin)."""
    replies: list[Reply] = []
    _raise_event_flags(world, inst)
    for _ in range(len(inst.adventure.chapters) + 1):    # bound against content cycles
        edge = next((e for e in inst.chapter().paths if _edge_ready(world, inst, e)), None)
        if edge is None:
            break
        replies += _enter_chapter(world, inst, edge.to)
        if inst.id not in world.running:      # a terminal chapter tore the instance down
            break
        _raise_event_flags(world, inst)
    return replies


def _raise_event_flags(world: WorldState, inst: AdventureInstance) -> None:
    """Turn the mechanical facts the engine owns into the flags content named."""
    flag = inst.adventure.on_all_down
    if not flag or not inst.roster:
        return
    members = [world.characters.get(node) for node in inst.roster]
    if all(c is None or not c.alive for c in members):
        inst.flags.add(flag)


def _edge_ready(world: WorldState, inst: AdventureInstance, edge: Edge) -> bool:
    return all(_edge_condition_met(world, inst, c) for c in edge.conditions)


def _edge_condition_met(world: WorldState, inst: AdventureInstance, cond: str) -> bool:
    """Edge conditions: `flag.*` reads THIS instance (not a character — a story
    transition is about the adventure, not any one member); `world.*` reads the
    shared world, same as everywhere else. Any other verb is false here."""
    negated, verb, arg = conditions.split(cond)
    if verb == "flag":
        holds = arg in inst.flags
    elif verb == "world":
        holds = arg in world.flags
    else:
        holds = False
    return holds != negated


def _enter_chapter(world: WorldState, inst: AdventureInstance, target: str) -> list[Reply]:
    """Move one adventure to `target`: drop the fights and creatures of the rooms
    it is leaving, relocate **its members** (never the whole world), and announce.
    A terminal chapter ends the adventure and sends everyone back to the room
    they entered from, freeing its channel slots."""
    leaving = inst.locations()
    for loc in leaving:                          # the rooms we are leaving
        world.combats.pop(loc, None)
    inst.current_chapter = target
    inst.monsters = monsters_for_chapter(inst.adventure, target, world.bestiary)

    chapter = inst.chapter()
    world.flags.update(chapter.set_world_flags)  # the outcome marks the world
    banner = chapter.announce or f"{chapter.title}: {chapter.description}"
    dest = chapter.locations[0] if chapter.locations else None

    # An ending is what the content *declared*, not merely a chapter that happens
    # to have no rooms: a terminal chapter may still carry an epilogue room, and
    # if we inferred endings from emptiness that adventure would never close and
    # its channel slots would stay taken for the rest of the session.
    if chapter.terminal or dest is None:
        # An ending: tell the roster how it went, then put them back in the world.
        members = list(inst.roster)
        replies = [Reply("dm", node, banner) for node in members]
        world.send_home(inst, to=chapter.return_to)
        for node in members:
            char = world.characters.get(node)
            if char is not None:
                replies.append(Reply("dm", node, render.look_text(world, node, char)))
        return replies

    # Relocate the living members first, so each player's "who's here" is
    # consistent when we render their context.
    for node in inst.roster:
        char = world.characters.get(node)
        if char is not None and char.alive:
            char.location = dest
            char.drop_stealth()         # relocated by the story: openly

    # The news goes out on EVERY frequency the adventure was using, so whoever
    # was in any room hears it; a frequency now carrying a new room is
    # addressed by that room (delivery maps rooms to slots, old and new).
    where = ", ".join(vocab.CHAPTER_ROOM.format(name=render.loc_name(world, loc),
                                                channel=world.channel_label(loc))
                      for loc in chapter.locations)
    news = f"{banner}\n{vocab.CHAPTER_WHERE.format(where=where)}"
    by_frequency = dict(enumerate(leaving))
    by_frequency.update(enumerate(chapter.locations))
    # Where the group now stands also hears the room itself — once, for all
    # (Marco, 2026-09-25: it came by DM to each, and belongs on the channel).
    living = [world.characters[n] for n in inst.roster
              if n in world.characters and world.characters[n].alive]
    staged = f"{news}\n{render.room_text(world, living[0])}" if living else news
    replies = [Reply("channel", room, staged if room == dest else news)
               for room in by_frequency.values()]
    # By DM only a pointer: DM-only readers must not miss that the story
    # moved (playtest 2026-09-24), without the whole text twice on the air.
    pointer = vocab.CHAPTER_POINTER.format(channel=world.channel_label(dest) or dest)
    replies += [Reply("dm", node, pointer) for node in inst.roster
                if node in world.characters and world.characters[node].alive]
    return replies
