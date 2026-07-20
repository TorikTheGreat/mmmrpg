"""Guided character creation: walk an origin's decision graph over DM.

The player DMs `crear <name>`, then answers a short sequence of prompts: an
origin, one choice per origin step, and finally a free description (asked
last, so the backstory just built can inspire it). Each choice records its
effects and lore; nothing is rolled until the end, when the effects are
replayed from the character's seed — so the finished character is
reproducible from the seed and the choices made.
"""

from __future__ import annotations

from . import render
from . import vocab_es as vocab
from .model import Origin
from .reply import Reply
from .state import (
    PendingCreation, WorldState, apply_effects, character_rng, full_heal, new_character,
)


def start_creation(world: WorldState, node: str, name: str) -> list[Reply]:
    """Begin creating a character for `node`, or refuse if it already has one."""
    existing = world.characters.get(node)
    if existing is not None and existing.alive:        # a dead character may be replaced
        return [Reply("dm", node, vocab.ALREADY_HAS_CHARACTER.format(name=existing.name))]
    world.pending[node] = PendingCreation(name=name, seed=world.next_seed())
    intro = vocab.CREATING.format(name=name)
    return [Reply("dm", node, f"{intro}\n{vocab.CHOOSE_ORIGIN.format(options=_list_origins(world))}")]


def advance_creation(world: WorldState, node: str, text: str) -> list[Reply]:
    """Advance an in-progress creation with the player's latest DM text."""
    pending = world.pending[node]
    text = text.strip()

    if pending.stage == "choose_origin":
        order = _origin_order(world)
        idx = _parse_choice(text, len(order))
        if idx is None:
            return [Reply("dm", node, vocab.INVALID_CHOICE)]
        origin = world.origins[order[idx]]
        pending.origin = origin.id
        pending.step = origin.start
        pending.stage = "step"
        return [Reply("dm", node, f"{origin.intro}\n{_present_step(origin, origin.start)}")]

    if pending.stage == "step":
        origin = world.origins[pending.origin]
        options = origin.steps[pending.step].options
        idx = _parse_choice(text, len(options))
        if idx is None:
            return [Reply("dm", node, vocab.INVALID_CHOICE)]

        option = options[idx]
        pending.effects.append(option.effects)
        pending.backstory.append(option.lore)
        confirm = vocab.CHOICE_MADE.format(lore=option.lore, effects=_format_effects(option.effects))
        if option.next is not None:
            pending.step = option.next
            return [Reply("dm", node, f"{confirm}\n{_present_step(origin, option.next)}")]
        # Backstory done -> ask for the free description last, so it can be
        # inspired by the events the player just chose.
        pending.stage = "describe"
        return [Reply("dm", node, f"{confirm}\n{vocab.ASK_DESCRIPTION.format(name=pending.name)}")]

    # pending.stage == "describe" (final refinement)
    pending.description = "" if text == "-" else text
    return _finalize(world, node, pending)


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
    char.backstory = list(pending.backstory)
    full_heal(char)   # max_hp may have changed; start at full

    world.forget(node)                   # a replaced character leaves any adventure roster behind
    char.location = world.spawn          # you are born into the world, never into an adventure
    world.characters[node] = char

    replies: list[Reply] = []
    if char.location:                       # let others in the room see the newcomer
        replies.append(Reply("channel", char.location, vocab.BORN_PUBLIC.format(name=char.name)))
    born = vocab.BORN_SUFFIX.format(location=render.loc_name(world, char.location))
    replies.append(Reply("dm", node, f"{render.status_line(char)}\n{born}"))
    return replies


# --- helpers -----------------------------------------------------------

def _origin_order(world: WorldState) -> list[str]:
    """A stable numbered ordering of the available origin ids."""
    return sorted(world.origins)


def _list_origins(world: WorldState) -> str:
    return "\n".join(f"{i}) {world.origins[oid].name}"
                     for i, oid in enumerate(_origin_order(world), start=1))


def _present_step(origin: Origin, step_id: str) -> str:
    step = origin.steps[step_id]
    opts = "\n".join(f"{i}) {o.text}" for i, o in enumerate(step.options, start=1))
    return f"{step.prompt}\n{opts}"


def _parse_choice(text: str, count: int) -> int | None:
    """Parse a 1-based menu choice into a 0-based index, or None if invalid."""
    tokens = text.split()
    if not tokens or not tokens[0].isdecimal():   # isdecimal(): exactly what int() accepts
        return None
    n = int(tokens[0])
    return n - 1 if 1 <= n <= count else None


def _format_effects(effects: dict) -> str:
    return ", ".join(f"{vocab.STAT_LABELS.get(stat, stat)} {expr}"
                     for stat, expr in effects.items())
