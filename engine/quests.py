"""Sidequests: an ordered series of objectives a character works through.

The whole system speaks flags, on purpose (the design's modular event
functions): an objective is a set of conditions over flags the engine's event
hooks raise — an option chosen, a creature's death (`on_death`), a chapter
reached (`set_world_flags`), an item held — and completing a quest raises
flags of its own. New kinds of sidequest need no new quest machinery, only a
new event function that turns some mechanical fact into a flag.

`advance` runs after every command (like the story graph): it starts any
quest whose `start_when` holds, walks each active quest past every objective
whose `done_when` holds, and completes it — granting the `[complete]` block
and telling the player by DM. Reputation announcements follow the same rule
as dialogue: private by default, public only where content says so
(`complete_announce`).
"""

from __future__ import annotations

from . import render, reserved_flags, settlements, vocab
from .reply import Reply
from .state import Character, QuestProgress, WorldState, apply_effects, settle_debt


def grant(world: WorldState, node: str, char: Character, quest_id: str) -> list[Reply]:
    """Start a quest for a character (idempotent: re-granting is silent)."""
    quest = world.quests.get(quest_id)
    if quest is None or quest_id in char.quests:
        return []               # loader-validated; a re-grant just isn't news
    progress = QuestProgress()
    # Objectives already met at the moment of granting (the tutorial's first
    # one is met by the very answer that grants it) are skipped silently, so
    # the start message names the goal that is actually next — not a stale
    # one immediately followed by "now: ..." (playtest 2026-09-24). The last
    # objective is left for the sweep, which completes the quest properly.
    while (progress.objective < len(quest.objectives) - 1
           and all(world.condition_met(char, c)
                   for c in quest.objectives[progress.objective].done_when)):
        progress.objective += 1
    char.quests[quest_id] = progress
    current = quest.objectives[progress.objective]
    return [Reply("dm", node, vocab.QUEST_STARTED.format(
        name=quest.name, description=quest.description, objective=current.description))]


def advance(world: WorldState) -> list[Reply]:
    """Drive every character's quests forward after a state change."""
    replies: list[Reply] = []
    for node, char in world.characters.items():
        if not char.alive:
            continue
        replies += _auto_start(world, node, char)
        for quest_id, progress in char.quests.items():
            if not progress.done:
                replies += _advance_one(world, node, char, quest_id, progress)
    return replies


def _auto_start(world: WorldState, node: str, char: Character) -> list[Reply]:
    """The second way in (besides `give_quest`): a quest that declares
    `start_when` starts by itself the moment its conditions hold."""
    replies: list[Reply] = []
    for quest_id, quest in world.quests.items():
        if (quest.start_when and quest_id not in char.quests
                and reserved_flags.ABANDONED + quest_id not in char.flags     # they said no
                and all(world.condition_met(char, c) for c in quest.start_when)):
            replies += grant(world, node, char, quest_id)
    return replies


def _advance_one(world: WorldState, node: str, char: Character,
                 quest_id: str, progress: QuestProgress) -> list[Reply]:
    """Walk one quest past every objective that now holds; complete at the end.

    Objectives are re-evaluated each pass, so one event may clear several in a
    row (you already held the sword when the quest asked for it)."""
    quest = world.quests[quest_id]
    replies: list[Reply] = []
    while progress.objective < len(quest.objectives):
        objective = quest.objectives[progress.objective]
        if not all(world.condition_met(char, c) for c in objective.done_when):
            return replies
        progress.objective += 1
        if progress.objective < len(quest.objectives):
            nxt = quest.objectives[progress.objective]
            replies.append(Reply("dm", node, vocab.QUEST_ADVANCED.format(
                name=quest.name, objective=nxt.description)))
    progress.done = True
    return replies + _complete(world, node, char, quest)


def _complete(world: WorldState, node: str, char: Character, quest) -> list[Reply]:
    """Grant the `[complete]` block — the option-effect vocabulary again."""
    char.flags.update(quest.complete_set_flags)
    char.flags.difference_update(quest.complete_clear_flags)
    world.flags.update(quest.complete_set_world_flags)
    char.inventory.extend(quest.complete_give_items)
    owed = 0
    if quest.complete_effects:
        apply_effects(char, quest.complete_effects, world.dialogue_rng())
        char.hp = min(char.hp, char.max_hp)
        owed = settle_debt(char)
    catalog = world.campaign.shop.by_id() if world.campaign.shop else {}
    item_names = render.item_refs(catalog, quest.complete_give_items)
    replies = [Reply("dm", node, completion_text(quest, item_names))]
    if owed:
        replies.append(Reply("dm", node, vocab.IN_DEBT.format(amount=owed)))
    if quest.complete_announce and char.location:
        replies.append(Reply("channel", char.location, quest.complete_announce))
    if quest.complete_found_settlement:
        replies += settlements.found(world, node, char, quest.complete_found_settlement)
    return replies


def completion_text(quest, item_names: list[str]) -> str:
    """The quest-completed DM — shared with the loader's length check, so the
    estimate can never drift from what is actually sent."""
    parts = [vocab.QUEST_DONE.format(name=quest.name)]
    if quest.complete_lore:
        parts.append(quest.complete_lore)
    if quest.complete_effects:
        parts.append(f"({render.format_effects(quest.complete_effects)})")
    if item_names:
        parts.append(vocab.RECEIVED.format(items=", ".join(item_names)))
    return "  ".join(parts)


def status_lines(world: WorldState, char: Character, *, done: bool = False) -> str:
    """The `misiones` view: the ACTIVE quests and the objective each is on —
    or, with `done`, the finished ones (`misiones cumplidas`). Split on
    Marco's call: the finished list only grows, and the everyday view must
    stay short enough to read (and to fit a packet)."""
    lines = []
    for quest_id, progress in char.quests.items():
        quest = world.quests.get(quest_id)
        if quest is None or progress.done != done:
            continue
        if done:
            lines.append(vocab.QUEST_LINE_DONE.format(name=quest.name))
        else:
            objective = quest.objectives[progress.objective]
            lines.append(vocab.QUEST_LINE.format(name=quest.name,
                                                 objective=objective.description))
    if lines:
        return "\n".join(lines)
    return vocab.NO_DONE_QUESTS if done else vocab.NO_QUESTS
