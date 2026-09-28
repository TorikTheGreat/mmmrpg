"""Guided character creation: walk an origin's decision graph over DM.

The player DMs `crear <name>`, then answers a short sequence of prompts: an
origin, one choice per origin step, and finally a free description (asked
last, so the backstory just built can inspire it). Each choice records its
effects and lore; nothing is rolled until the end, when the effects are
replayed from the character's seed — so the finished character is
reproducible from the seed and the choices made.

Origins ride the same interaction graph as NPC dialogue and prologues
(`engine/interaction.py` holds the shared pieces); this module differs in one
way only: there is no live character yet, so consequences are *recorded* on
the pending draft and applied at finalize, instead of immediately.
"""

from __future__ import annotations

from . import quests, render, secret_channels, settlements, vocab
from .interaction import parse_choice, step_replies, visible_options
from .render import format_effects
from .model import InteractionOption, Origin
from .reply import Reply
from .state import (
    STAGE_CHOOSE_ORIGIN, STAGE_DESCRIBE, STAGE_STEP, PendingCreation, WorldState,
    apply_effects, character_rng, full_heal, new_character, settle_debt,
)


def start_creation(world: WorldState, node: str, name: str) -> list[Reply]:
    """Begin creating a character for `node`. The caller (the dispatcher's
    `crear` gate) has already refused a node whose character is alive."""
    world.pending[node] = PendingCreation(name=name, seed=world.next_seed())
    intro = vocab.CREATING.format(name=name)
    return [Reply("dm", node, f"{intro}\n{vocab.CHOOSE_ORIGIN}"),
            Reply("dm", node, _list_origins(world), block=True)]


def advance_creation(world: WorldState, node: str, text: str) -> list[Reply]:
    """Advance an in-progress creation with the player's latest DM text."""
    pending = world.pending[node]
    stage = _STAGES[pending.stage]
    return stage(world, node, pending, text.strip())


def _choose_origin(world: WorldState, node: str, pending: PendingCreation,
                   text: str) -> list[Reply]:
    """The first answer: which origin, by its number in the list."""
    order = _origin_order(world)
    idx = parse_choice(text, len(order))
    if idx is None:
        return [Reply("dm", node, vocab.INVALID_CHOICE)]
    origin = world.origins[order[idx]]
    pending.origin = origin.id
    pending.stage = STAGE_STEP
    return _stand_on(world, node, pending, origin, origin.graph.start, lead=origin.intro)


def _answer_step(world: WorldState, node: str, pending: PendingCreation,
                 text: str) -> list[Reply]:
    """One choice of the origin's graph: record what it grants (applied at
    finalize), then the next step — or, the backstory done, the description."""
    origin = world.origins[pending.origin]
    options = origin.graph.steps[pending.step].options
    idx = parse_choice(text, len(pending.shown))
    if idx is None:
        return [Reply("dm", node, vocab.INVALID_CHOICE)]

    option = options[pending.shown[idx]]
    _record(pending, option)
    confirm = vocab.CHOICE_MADE.format(lore=option.lore, effects=format_effects(option.effects))
    if option.next is not None:
        return _stand_on(world, node, pending, origin, option.next, lead=confirm)
    # Asked last, so the free description can be inspired by the events the
    # player just chose.
    pending.stage = STAGE_DESCRIBE
    return [Reply("dm", node, f"{confirm}\n{vocab.ASK_DESCRIPTION.format(name=pending.name)}")]


def _describe(world: WorldState, node: str, pending: PendingCreation,
              text: str) -> list[Reply]:
    """The last answer: the player's own words («-» skips them) — then birth."""
    pending.description = "" if text == "-" else text
    return _finalize(world, node, pending)


_STAGES = {
    STAGE_CHOOSE_ORIGIN: _choose_origin,
    STAGE_STEP: _answer_step,
    STAGE_DESCRIBE: _describe,
}


def _record(pending: PendingCreation, option: InteractionOption) -> None:
    """Keep a choice's consequences on the draft, in order, for finalize."""
    pending.effects.append(option.effects)
    pending.backstory.append(option.lore)
    pending.flags += option.set_flags
    pending.items += option.give_items
    pending.world_flags += option.set_world_flags
    if option.give_quest:
        pending.quest_ids.append(option.give_quest)
    if option.give_channel:
        pending.channel_ids.append(option.give_channel)
    if option.join_faction:
        pending.faction = option.join_faction


def _stand_on(world: WorldState, node: str, pending: PendingCreation, origin: Origin,
              step_id: str, *, lead: str = "") -> list[Reply]:
    """Put the draft on a step and render it (narrative, then option block).

    Origins carry no conditions (the loader rejects them: there is no
    character yet to evaluate against), so every option is always visible —
    `shown` is kept anyway so creation and dialogue share one answer-mapping
    mechanism, and the save schema stays uniform.
    """
    step = origin.graph.steps[step_id]
    pending.step = step_id
    pending.shown = visible_options(world, step, None)
    return step_replies(node, step, pending.shown, lead=lead, leave=False)


def _finalize(world: WorldState, node: str, pending: PendingCreation) -> list[Reply]:
    """Roll the recorded effects from the seed, birth the character, and place it."""
    world.pending.pop(node, None)
    char = new_character(pending.name, world.campaign.character_start, seed=pending.seed)
    char.origin = pending.origin or ""
    if pending.description:                 # otherwise keep new_character's default
        char.description = pending.description

    rng = character_rng(char)
    for effects in pending.effects:
        apply_effects(char, effects, rng)
    owed = settle_debt(char)                # an origin may cost more than the start gold
    char.backstory = list(pending.backstory)
    char.flags.update(pending.flags)
    char.inventory.extend(pending.items)
    char.faction = pending.faction          # an origin may bring a character into a faction
    full_heal(char)   # max_hp may have changed; start at full

    world.flags.update(pending.world_flags)
    world.forget(node)                   # a replaced character leaves any adventure roster behind
    char.location = world.spawn          # you are born into the world, never into an adventure
    world.characters[node] = char

    replies: list[Reply] = []
    if char.location:                       # let others in the room see the newcomer
        replies.append(Reply("channel", char.location, vocab.BORN_PUBLIC.format(name=char.name)))
    born = vocab.BORN_SUFFIX.format(location=render.loc_ref(world, char.location))
    replies.append(Reply("dm", node, f"{render.status_line(world, char, place=False)}\n{born}"))
    if owed:
        replies.append(Reply("dm", node, vocab.IN_DEBT.format(amount=owed)))
    if world.campaign.welcome:
        replies.append(Reply("dm", node, world.campaign.welcome))
    for quest_id in pending.quest_ids:      # a starter quest arrives with the birth notice
        replies += quests.grant(world, node, char, quest_id)
    for channel_id in pending.channel_ids:  # ...and so does an origin's secret channel
        replies += secret_channels.grant(world, node, char, channel_id)
    if char.faction:                        # ...and a faction's founded settlements' keys
        replies += settlements.keys_for_faction(world, node, char)
    return replies


# --- helpers -----------------------------------------------------------

def _origin_order(world: WorldState) -> list[str]:
    """The origins as players see them numbered: the campaign's declared
    `order` first, then by id (a stable order either way)."""
    return sorted(world.origins, key=lambda oid: (world.origins[oid].order, oid))


def _list_origins(world: WorldState) -> str:
    """The origins as a numbered option block."""
    return "\n".join(f"{i}) {world.origins[oid].name}"
                     for i, oid in enumerate(_origin_order(world), start=1))
