"""`abandonar`: walking away from an adventure or a quest.

Marco's rule (playtest 2026-09-24): a player who dislikes where a story went
can always leave it — and what leaving COSTS is the designer's call, because
it depends on the narrative. So the engine does the mechanics and reports the
fact; content decides the meaning:

- it always marks the leaver `abandoned.<id>` (an engine-raised flag any NPC,
  quest or hook can read: "you ran from that job");
- an adventure may declare an `[abandon]` block for immediate consequences
  (lore, effects, flags, world flags, a line the room hears);
- an abandoned quest is not auto-started again by its `start_when` (the
  player said no); content can still offer it again explicitly.
"""

from __future__ import annotations

from . import interaction, movement, names, render, reserved_flags, vocab
from .reply import Reply
from .state import Character, WorldState


def abandon(world: WorldState, node: str, char: Character, query: str) -> list[Reply]:
    """`abandonar` (the adventure you're in) or `abandonar <misión>`."""
    active = [(qid, world.quests[qid].name) for qid, p in char.quests.items()
              if not p.done and qid in world.quests]
    if query:
        quest_id = names.find(query, active)
        if quest_id is not None:
            return _abandon_quest(world, node, char, quest_id)
        inst = world.instance_for(char)
        if inst and names.find(query, [(inst.id, inst.adventure.title)]):
            return _abandon_adventure(world, node, char)
        return [Reply("dm", node, vocab.ABANDON_NOTHING.format(what=query))]
    if char.adventure:
        return _abandon_adventure(world, node, char)
    return [Reply("dm", node, vocab.ABANDON_WHAT)]


def _abandon_quest(world: WorldState, node: str, char: Character,
                   quest_id: str) -> list[Reply]:
    """Drop an active quest, marked so its `start_when` won't offer it again."""
    char.quests.pop(quest_id, None)
    char.flags.add(reserved_flags.ABANDONED + quest_id)
    return [Reply("dm", node, vocab.ABANDONED_QUEST.format(
        name=world.quests[quest_id].name))]


def _abandon_adventure(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Walk out of the adventure you're in — never mid-fight or caged — back
    to the world room you entered from, after the content's `[abandon]`."""
    inst = world.instance_for(char)
    if inst is None:
        return [Reply("dm", node, vocab.ABANDON_WHAT)]
    refusal = movement.blocked(world, node, char, in_fight=vocab.ABANDON_IN_COMBAT)
    if refusal:
        return refusal

    # Consequences land while still in the room: the room hears the announce.
    char.flags.add(reserved_flags.ABANDONED + inst.id)
    replies = [Reply("dm", node, vocab.ABANDONED_ADVENTURE.format(title=inst.adventure.title))]
    if inst.adventure.on_abandon:
        replies += interaction.apply_block(world, node, char, inst.adventure.on_abandon)

    origin = char.location
    home = world.leave_adventure(node)
    interaction.end_conversation(world, node)   # no conversation survives the exit
    replies += movement.announce_move(char, origin, home)
    replies.append(Reply("dm", node, render.look_text(world, node, char)))
    return replies
