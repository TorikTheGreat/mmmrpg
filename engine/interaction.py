"""The generic interaction walker: NPC dialogue and adventure entry prologues.

One primitive serves four uses — character creation, the tutorial, an
adventure's entry prologue and NPC dialogue (creation keeps its own wrapper in
`creation.py` because it builds a character that doesn't exist yet; everything
that walks a *live* character through a graph lives here). A step's prompt and
its visible options go out by DM; the player answers with a number; effects
apply immediately; an ending option may admit the player into an adventure
**through its hook** — the walker calls `admit`, which still checks the entry
conditions, so content cannot bypass the gate and no `unirse` command exists.

Conditions gate what an option *shows*, per player, evaluated by THE single
condition evaluator (`WorldState.condition_met`: flag./has./world./quest./
faction.; unknown = false, so aspirational content never fires by accident).
The indices actually shown are remembered on the pending state, so the
player's numbered answer maps onto what they saw even if their state shifted
between prompt and reply.

An NPC talk is bound to the room it began in — walking away ends it. That is
presence-as-authorization applied to conversation: you talk to who is where
you are.
"""

from __future__ import annotations

from . import combat, quests, render, secret_channels, settlements
from . import vocab_es as vocab
from .model import Interaction, InteractionOption, InteractionStep
from .render import format_effects
from .reply import Reply
from .state import (
    Character, PendingDialogue, WorldState, apply_rolled, roll_effects,
)

# --- conditions ---------------------------------------------------------

def visible_options(world: WorldState, step: InteractionStep,
                    char: Character | None) -> list[int]:
    """Indices of the options this character gets to see (conditions AND).
    Evaluated by the world's single condition evaluator, so an option's gate
    means the same thing as an entry hook's or a quest objective's."""
    return [i for i, opt in enumerate(step.options)
            if all(world.condition_met(char, c) for c in opt.conditions)]


# --- presenting a step --------------------------------------------------

def present_step(step: InteractionStep, shown: list[int]) -> str:
    """The prompt plus the visible options, numbered as the player will answer."""
    opts = "\n".join(f"{n}) {step.options[i].text}" for n, i in enumerate(shown, start=1))
    return f"{step.prompt}\n{opts}" if opts else step.prompt


# --- starting -----------------------------------------------------------

def start_talk(world: WorldState, node: str, char: Character, npc_id: str) -> list[Reply]:
    """`hablar <npc>`: open a dialogue with an NPC standing in your room."""
    npc = next((n for n in world.npcs_for(char) if n.id == npc_id), None)
    if npc is None:
        return [Reply("dm", node, vocab.NO_NPC.format(npc=npc_id))]
    intro = npc.name if not npc.description else f"{npc.name} — {npc.description}"
    return _enter_step(world, node, char, npc.dialogue, PendingDialogue(
        kind="npc", source=npc.id, step="", location=char.location), header=intro)


def start_prologue(world: WorldState, node: str, char: Character,
                   adventure_id: str) -> list[Reply]:
    """Begin an adventure's entry prologue (reached from content, e.g. an NPC
    option — never from a command).

    The hook must already be earned, and there must be room to run the
    adventure: both are checked *before* the walk, so a player is never led
    through a prologue whose door cannot open."""
    adventure = world.adventures.get(adventure_id)
    if adventure is None or adventure.prologue is None:
        return []                        # loader-validated; be defensive at runtime
    refusal = _door_refusal(world, node, char, adventure_id)
    if refusal:
        return refusal
    return _enter_step(world, node, char, adventure.prologue, PendingDialogue(
        kind="prologue", source=adventure_id, step="", location=char.location),
        header=adventure.title)


def _door_refusal(world: WorldState, node: str, char: Character,
                  adventure_id: str) -> list[Reply] | None:
    """Why entry cannot happen right now — or None if the door would open.

    Mirrors `admit`'s own refusals so a player is told *before* anything is
    granted or walked, and mid-adventure members can't be led into another
    adventure (membership is exclusive)."""
    if any(f.startswith("atrapado.") for f in char.flags):
        return [Reply("dm", node, vocab.CANT_MOVE_TRAPPED)]   # a door is movement too
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        # Same rule (and fiction) as `ir`: no slipping out a side door
        # mid-melee. Without this, a re-door admission would leave the member
        # in the old room's turn order — an unendable cross-room fight.
        return [Reply("dm", node, vocab.CANT_MOVE_IN_COMBAT)]
    if char.adventure and char.adventure != adventure_id:
        return [Reply("dm", node, vocab.ALREADY_INSIDE)]
    if not world.may_enter(node, adventure_id):
        return [Reply("dm", node, vocab.ENTRY_LOCKED)]
    if adventure_id not in world.running and len(world.running) >= world.max_running:
        return [Reply("dm", node, vocab.NO_ADVENTURE_SLOT)]
    return None


def _enter_step(world: WorldState, node: str, char: Character, graph: Interaction,
                pending: PendingDialogue, *, header: str = "") -> list[Reply]:
    """Stand the player on a step (the graph's start, or a `next`): compute what
    they see, remember it, and prompt them — or end if nothing is visible."""
    step = graph.steps[pending.step or graph.start]
    shown = visible_options(world, step, char)
    if not shown:
        # Every option is condition-hidden: a dead end for THIS character.
        # Ending politely beats trapping them in an unanswerable prompt.
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_OVER)]
    pending.step, pending.shown = step.id, shown
    world.pending[node] = pending
    text = present_step(step, shown)
    return [Reply("dm", node, f"{header}\n{text}" if header else text)]


# --- advancing ----------------------------------------------------------

def advance_dialogue(world: WorldState, node: str, text: str) -> list[Reply]:
    """Route a player's DM into their pending dialogue."""
    pending = world.pending[node]
    char = world.characters.get(node)
    if char is None or not char.alive:
        world.pending.pop(node, None)     # the conversation died with them
        return [Reply("dm", node, vocab.YOU_ARE_DEAD)]
    if pending.location and char.location != pending.location:
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]
    if pending.kind == "npc" and all(n.id != pending.source for n in world.npcs_for(char)):
        # The room-id check above is a bare string compare, and chapter
        # transitions / send_home can relocate a character into a room that
        # *shares* the old id without any cancel hook firing. The invariant
        # that actually matters is "the NPC is standing where you are" — so
        # re-check presence itself, whatever moved whom.
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]

    graph = _graph_of(world, pending)
    if graph is None or pending.step not in graph.steps:
        world.pending.pop(node, None)     # content changed underneath (restore validates,
        return [Reply("dm", node, vocab.DIALOGUE_OVER)]   # but belt and braces)
    step = graph.steps[pending.step]

    idx = parse_choice(text, len(pending.shown))
    if idx is None:
        return [Reply("dm", node, vocab.INVALID_CHOICE)]
    option = step.options[pending.shown[idx]]

    # Marco's rule: no transaction takes more than you have. The purse check
    # runs before ANY consequence — no flags, no ending, no door — and the
    # dialogue stays on this step so the player can retry or pick otherwise.
    rolled = roll_effects(option.effects, world.dialogue_rng()) if option.effects else {}
    if char.gold + rolled.get("gold", 0) < 0:
        return [Reply("dm", node, vocab.CANT_AFFORD.format(
            cost=-rolled["gold"], gold=char.gold))]

    target = option.enter or option.prologue
    gate_lines = None
    if target:
        # A placing ending grants nothing until the door is known to open —
        # otherwise a failed entry (slot taken meanwhile) would hand out the
        # option's items/effects and let a retry collect them again. Flags and
        # membership DO apply first: the very option may raise the flag — or
        # join the faction — that is its own key ("enroll and enter").
        world.pending.pop(node, None)
        gate_lines, gate_replies = _gate_effects(world, node, char, option)
        refusal = _door_refusal(world, node, char, target)
        if refusal:
            # The door stayed shut but the gate effects stand (entry deferred,
            # membership kept) — and anything that changed must be SAID: on
            # LoRa, a player silently enrolled would first learn it from
            # `estado`, which reads as a bug, not a story. Their new faction's
            # settlement keys travel with the membership, door or no door.
            if gate_lines:
                refusal.insert(0, Reply("dm", node, "  ".join(gate_lines)))
            return gate_replies + refusal
    else:
        gate_lines, gate_replies = None, []

    replies = _apply_option(world, node, char, option, gate_lines=gate_lines,
                            rolled=rolled)
    replies = gate_replies + replies
    if not char.alive:                    # a lethal effect ends the talk — and a
        world.pending.pop(node, None)     # corpse is never walked on or admitted
        return replies + [Reply("dm", node, vocab.YOU_ARE_DEAD)]
    if option.next is not None:
        pending.step = option.next
        return replies + _enter_step(world, node, char, graph, pending)

    world.pending.pop(node, None)         # the interaction ends here...
    if option.prologue:                   # ...by handing off to a prologue,
        return replies + start_prologue(world, node, char, option.prologue)
    if option.enter:                      # ...by walking through the hook,
        return replies + _admit(world, node, char, option)
    # ...or by simply being over — always said out loud: on LoRa, silence
    # reads as a lost message and the player re-sends into the void.
    return replies or [Reply("dm", node, vocab.DIALOGUE_OVER)]


def cancel_if_left(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Called after a move: walking away from a room-bound dialogue ends it."""
    pending = world.pending.get(node)
    if (isinstance(pending, PendingDialogue) and pending.location
            and char.location != pending.location):
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]
    return []


def _graph_of(world: WorldState, pending: PendingDialogue) -> Interaction | None:
    """Resolve the graph a pending dialogue is walking (npc vs prologue)."""
    if pending.kind == "npc":
        npc = world.npcs.get(pending.source)
        return npc.dialogue if npc else None
    adventure = world.adventures.get(pending.source)
    return adventure.prologue if adventure else None


def _gate_effects(world: WorldState, node: str, char: Character,
                  option: InteractionOption) -> tuple[list[str], list[Reply]]:
    """Flags and faction membership — the consequences a placing ending must
    apply BEFORE its door check, because either may be the door's own key
    (an entry hook can read `flag.*` or `faction.*`). Returns the confirmation
    lines AND the replies membership itself owes (a new member's settlement
    keys travel with the join, on every path — including a refused door)."""
    char.flags.update(option.set_flags)
    lines: list[str] = []
    replies: list[Reply] = []
    if option.leave_faction and char.faction:
        old = world.factions.get(char.faction)
        lines.append(vocab.LEFT_FACTION.format(name=old.name if old else char.faction))
        char.faction = ""
    if option.join_faction:
        char.faction = option.join_faction
        joined = world.factions.get(option.join_faction)
        lines.append(vocab.JOINED_FACTION.format(
            name=joined.name if joined else option.join_faction))
        replies += settlements.keys_for_faction(world, node, char)
    return lines, replies


def _apply_option(world: WorldState, node: str, char: Character,
                  option: InteractionOption, *,
                  gate_lines: list[str] | None = None,
                  rolled: dict[str, int] | None = None) -> list[Reply]:
    """One choice's immediate consequences: flags, items, quest, stat effects,
    lore — and, when the content asked for witnesses, a public announcement.

    Unlike creation (which defers its rolls to finalize and replays them from
    the character seed), a live character's effects apply now, each choice
    drawing from its own seeded stream (`dialogue_rng`). `gate_lines` is set
    when a placing ending already ran `_gate_effects` before its door check —
    the lines are kept, the effects are not re-applied."""
    if gate_lines is not None:
        faction_lines, joined_replies = gate_lines, []
        # (a placing ending already ran the gate: keys traveled with it)
    else:
        faction_lines, joined_replies = _gate_effects(world, node, char, option)
    char.flags.difference_update(option.clear_flags)
    world.flags.update(option.set_world_flags)
    char.inventory.extend(option.give_items)
    if rolled is None and option.effects:      # non-dialogue callers roll here
        rolled = roll_effects(option.effects, world.dialogue_rng())
    if rolled:
        apply_rolled(char, rolled)
        char.hp = min(char.hp, char.max_hp)   # a max_hp *drop* must not leave hp above it
    parts = []
    if option.lore:
        parts.append(option.lore)
    if option.effects:
        parts.append(f"({format_effects(option.effects)})")
    if option.give_items:
        names = ", ".join(render.item_names(world, option.give_items))
        parts.append(vocab.RECEIVED.format(items=names))
    parts += faction_lines
    replies = [Reply("dm", node, "  ".join(parts))] if parts else []
    if option.give_channel:
        # Always its own DM, never folded into lore or announced: the key is
        # the one string in the game that must never touch a shared channel.
        replies += secret_channels.grant(world, node, char, option.give_channel)
    if option.rotate_channel:
        replies += secret_channels.rotate(world, option.rotate_channel)
    if option.found_settlement:
        replies += settlements.found(world, node, char, option.found_settlement)
    replies += joined_replies      # a new member's settlement keys, if any
    if option.announce and char.location:
        # The one crack of publicity in an otherwise private dialogue: the
        # room witnesses exactly the line the content chose, nothing more.
        replies.append(Reply("channel", char.location, option.announce))
    if option.give_quest:
        replies += quests.grant(world, node, char, option.give_quest)
    return replies


def _admit(world: WorldState, node: str, char: Character, option: InteractionOption) -> list[Reply]:
    """An ending that walks the player through an adventure's hook.

    `admit` re-checks the entry conditions — content cannot bypass the gate.
    The caller already ran `_door_refusal`, so a None here is a race we don't
    expect; still, tell the player rather than fall silent."""
    origin = char.location                    # the world room being left behind
    inst = world.admit(node, option.enter, at=option.at or None)
    if inst is None:
        refusal = _door_refusal(world, node, char, option.enter)
        return refusal or [Reply("dm", node, vocab.NO_ADVENTURE_SLOT)]
    chapter = inst.chapter()
    replies = []
    if origin and origin != char.location:    # entry moves rooms like `ir` does:
        replies.append(Reply("channel", origin, vocab.LEAVES.format(name=char.name)))
    replies.append(Reply("channel", char.location, vocab.ARRIVES.format(name=char.name)))
    replies += combat.join_if_fighting(world, node, char)
    banner = f"{chapter.title}: {chapter.description}"
    replies.append(Reply("dm", node, f"{banner}\n{render.look_text(world, node, char)}"))
    return replies


# --- shared with the creation flow -------------------------------------

def parse_choice(text: str, count: int) -> int | None:
    """Parse a 1-based menu choice into a 0-based index, or None if invalid."""
    tokens = text.split()
    if not tokens or not tokens[0].isdecimal():   # isdecimal(): exactly what int() accepts
        return None
    n = int(tokens[0])
    return n - 1 if 1 <= n <= count else None
