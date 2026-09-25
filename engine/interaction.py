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

from . import combat, names, quests, render, secret_channels, settlements, stealth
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

def options_block(step: InteractionStep, shown: list[int]) -> str:
    """The visible options, numbered as the player will answer."""
    return "\n".join(f"{n}) {step.options[i].text}" for n, i in enumerate(shown, start=1))


def step_replies(node: str, step: InteractionStep, shown: list[int],
                 lead: str = "", *, kind: str = "dm", target: str = "") -> list[Reply]:
    """A step as two messages: the narrative (anything leading in + the
    prompt), then the option list as one unsplittable block — delivery keeps
    it whole and sends it last, so a player never decides on half a list.
    Addressed to the player by DM, or (a public scene) to the room."""
    target = target or node
    prompt = f"{lead}\n{step.prompt}" if lead else step.prompt
    replies = [Reply(kind, target, prompt)]
    opts = options_block(step, shown)
    if opts:
        replies.append(Reply(kind, target, opts, block=True))
    return replies


def _audience(pending: PendingDialogue, node: str) -> tuple[str, str]:
    """Where a dialogue's narration goes: the room for a public scene, else
    the player's DM (a decision's personal outcome stays personal too)."""
    if pending.mode == "scene":
        return "channel", pending.location
    return "dm", node


# --- starting -----------------------------------------------------------

def start_talk(world: WorldState, node: str, char: Character, query: str, *,
               public: bool = False, now: float = 0.0) -> list[Reply]:
    """`hablar <npc>`: open a dialogue with an NPC standing in your room —
    named by id or by name, the way `mirar` shows them (see engine/names).

    `!hablar` on an ADVENTURE channel opens a public scene instead (Marco,
    playtest 2026-09-24): one transmission the whole group hears, instead of
    the same conversation DMed to each. The first to speak holds the voice;
    the others are told they are listening. World channels stay private —
    the world is where the political and the secret live."""
    present = world.npcs_for(char)
    npc_id = names.find(query, [(n.id, n.name) for n in present])
    npc = next((n for n in present if n.id == npc_id), None)
    if npc is None:
        return [Reply("dm", node, vocab.NO_NPC.format(npc=query))]
    mode = ""
    if public:
        inst = world.instance_for(char)
        if inst is None or char.location not in inst.locations():
            return [Reply("dm", node, vocab.SCENE_ONLY_ADVENTURE.format(npc=npc.id))]
        if npc.private:
            return [Reply("dm", node, vocab.SCENE_PRIVATE_NPC.format(name=npc.name))]
        mine = world.pending.get(node)
        if (isinstance(mine, PendingDialogue) and mine.source == npc.id
                and mine.location == char.location and mine.mode in ("scene", "decision")):
            # Already in it (a decision waiting, or holding the voice): put the
            # question back in front of them, privately — never re-open the
            # scene and re-broadcast it to the whole room.
            return reminder(world, node)
        speaker = scene_speaker(world, char.location)
        if speaker is not None and speaker != node:
            return _join_scene(world, node, char, speaker, now)
        mode = "scene"
        _hold_voice(world, char.location, now)
    # Speaking up on the room's channel is acting in public: a hidden
    # speaker steps out first, like `!atacar` (and so is counted in the
    # group's decision, which skips whoever is still hiding).
    revealed = stealth.reveal(world, node, char) if mode == "scene" else []
    intro = npc.name if not npc.description else f"{npc.name}: {npc.description}"
    return revealed + _enter_step(world, node, char, npc.dialogue, PendingDialogue(
        kind="npc", source=npc.id, step="", location=char.location, mode=mode),
        header=intro)


# --- public scenes ------------------------------------------------------

def scene_speaker(world: WorldState, room: str) -> str | None:
    """Who holds the voice of the public scene in `room`, if one is open.

    A speaker moved away by something that fires no dialogue hook (a chapter
    transition, being sent home, abandoning, dying) leaves a stale scene
    behind: it is dropped here, on sight, so nobody "listens" to a ghost or
    inherits a conversation from a run of the adventure that is over."""
    speaker, stale = None, []
    for n, p in world.pending.items():
        if not (isinstance(p, PendingDialogue) and p.mode == "scene" and p.location == room):
            continue
        char = world.characters.get(n)
        if (char is not None and char.alive and char.location == room
                and any(npc.id == p.source for npc in world.npcs_for(char))):
            speaker = n
        else:
            stale.append(n)
    for n in stale:
        world.pending.pop(n, None)
    if speaker is None and stale:
        _end_scene(world, room)          # only when no live scene remains here
    return speaker


def _speaker_name(world: WorldState, speaker: str) -> str:
    char = world.characters.get(speaker)
    return char.name if char else speaker


def _hold_voice(world: WorldState, room: str, now: float) -> None:
    """(Re)start the speaker's clock — the combat turn limit, same fiction."""
    world.scene_deadlines[room] = now + world.campaign.turn_limit
    world.scene_lapsed.discard(room)


def _lapsed(world: WorldState, room: str, now: float) -> bool:
    deadline = world.scene_deadlines.get(room)
    if deadline is None:              # restored from a save: the clock restarts
        _hold_voice(world, room, now)
        return False
    return now >= deadline


def _end_scene(world: WorldState, room: str) -> None:
    world.scene_deadlines.pop(room, None)
    world.scene_lapsed.discard(room)


def _join_scene(world: WorldState, node: str, char: Character, speaker: str,
                now: float) -> list[Reply]:
    """Someone else speaks up in an open scene: they listen — unless the
    speaker went silent past the limit, in which case they take the voice
    and the question is put to the room again, from their side."""
    said, question = _take_voice(world, node, char, speaker, now)
    return said + question


def _take_voice(world: WorldState, node: str, char: Character, speaker: str,
                now: float) -> tuple[list[Reply], list[Reply]]:
    """(what is said about the voice, the re-presented question). Only when
    the voice actually changes hands does `node` become the scene's pending."""
    room = char.location
    if not _lapsed(world, room, now):
        return [Reply("dm", node, vocab.SCENE_LISTENING.format(
            name=_speaker_name(world, speaker)))], []
    mine = world.pending.get(node)
    if isinstance(mine, PendingDialogue):
        # Their own question first (a decision, or a private talk they were
        # having): taking the voice must never silently erase it.
        return reminder(world, node), []
    pending = world.pending.pop(speaker)
    graph = _graph_of(world, pending)
    step = graph.steps[pending.step] if graph else None
    # The new voice sees what THEIR conditions show — the old speaker's
    # gated options are not inherited with the conversation.
    shown = visible_options(world, step, char) if step else []
    # Speaking up in public is acting in public: a hidden taker steps out
    # (else the decision that may follow would skip its own speaker).
    said = stealth.reveal(world, node, char)
    said.append(Reply("channel", room, vocab.SCENE_TAKEOVER.format(name=char.name)))
    if not shown:
        _end_scene(world, room)
        return said + [Reply("channel", room, vocab.DIALOGUE_OVER)], []
    pending.shown = shown
    world.pending[node] = pending
    _hold_voice(world, room, now)
    return said, step_replies(node, step, shown, kind="channel", target=room)


def answer_in_room(world: WorldState, node: str, char: Character, room: str,
                   text: str, now: float) -> list[Reply] | None:
    """A bare `!<number>` on a room's channel: an answer to that room's scene
    or to one's own decision. None = not about any conversation here."""
    pending = world.pending.get(node)
    if (isinstance(pending, PendingDialogue) and pending.location == room
            and pending.mode in ("scene", "decision")):
        return advance_dialogue(world, node, text, now=now)
    speaker = scene_speaker(world, room)
    if speaker is None:
        return None
    old = world.pending[speaker]
    old_shown = list(old.shown)
    said, question = _take_voice(world, node, char, speaker, now)
    if world.pending.get(node) is not old or old.shown != old_shown:
        # Still listening, nothing to take — or their number referred to a
        # list they can't pick from: show them their own to answer again.
        return said + question
    return said + advance_dialogue(world, node, text, now=now)


def tick_scenes(world: WorldState, now: float) -> list[Reply]:
    """Announce, once, a speaker gone silent past the limit — from then on the
    first to answer takes the voice (the combat turn's fiction, for talk)."""
    replies: list[Reply] = []
    for room, deadline in list(world.scene_deadlines.items()):
        speaker = scene_speaker(world, room)
        if speaker is None:
            _end_scene(world, room)      # the scene ended some other way
            continue
        if now >= deadline and room not in world.scene_lapsed:
            world.scene_lapsed.add(room)
            replies.append(Reply("channel", room, vocab.SCENE_SILENT.format(
                name=_speaker_name(world, speaker))))
    return replies


def _open_decision(world: WorldState, node: str, char: Character,
                   pending: PendingDialogue, step: InteractionStep,
                   header: str) -> list[Reply]:
    """A scene reaches a decision point: the room sees the question once, and
    EACH player present gets their own answer to give — each with the options
    their own conditions show, each with their own consequences (Marco: no
    one earns fame for typing fastest). The scene ends; the decisions wait,
    without a timer, for whoever hasn't made theirs."""
    room = pending.location
    shown = visible_options(world, step, char)
    replies = step_replies(node, step, shown, lead=header, kind="channel", target=room)
    replies.insert(1, Reply("channel", room, vocab.DECISION_OPEN))
    _end_scene(world, room)
    world.pending.pop(node, None)
    for n, c in sorted(world.characters.items()):
        if c.location != room or not c.alive or (c.sneaking and n != node):
            continue                     # the speaker always decides (they spoke aloud)
        other = world.pending.get(n)
        if other is not None and n != node:
            continue                     # busy in their own conversation
        theirs = visible_options(world, step, c)
        if not theirs:
            continue
        world.pending[n] = PendingDialogue(kind=pending.kind, source=pending.source,
                                           step=step.id, shown=theirs, location=room,
                                           mode="decision")
        if n != node:
            # Also by DM: a player reading only their messages (the T-Deck's
            # easier view) must know a decision is waiting on them.
            who = world.npcs[pending.source].name if pending.source in world.npcs \
                else pending.source
            replies += [Reply("dm", n, vocab.DECISION_WAITING.format(who=who)),
                        Reply("dm", n, options_block(step, theirs), block=True)]
    return replies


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
    if stealth.is_trapped(char):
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
    kind, target = _audience(pending, node)
    if not shown:
        # Every option is condition-hidden: a dead end for THIS character.
        # Ending politely beats trapping them in an unanswerable prompt.
        world.pending.pop(node, None)
        if pending.mode == "scene":
            _end_scene(world, pending.location)
        return [Reply(kind, target, vocab.DIALOGUE_OVER)]
    if pending.mode == "scene" and step.decision:
        pending.step = step.id
        return _open_decision(world, node, char, pending, step, header)
    pending.step, pending.shown = step.id, shown
    world.pending[node] = pending
    return step_replies(node, step, shown, lead=header, kind=kind, target=target)


# --- advancing ----------------------------------------------------------

def advance_dialogue(world: WorldState, node: str, text: str, *,
                     now: float = 0.0) -> list[Reply]:
    """Route a player's answer (a DM, or `!n` in a scene) into their dialogue."""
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

    room = pending.location
    replies = _apply_option(world, node, char, option, gate_lines=gate_lines,
                            rolled=rolled,
                            public_room=room if pending.mode == "scene" else None)
    if pending.mode == "decision" and not step.private_choice:
        # The room sees what each one chose — group drama, by default.
        replies.insert(0, Reply("channel", room, vocab.DECISION_CHOICE.format(
            name=char.name, choice=option.text)))
    replies = gate_replies + replies
    if not char.alive:                    # a lethal effect ends the talk — and a
        world.pending.pop(node, None)     # corpse is never walked on or admitted
        return replies + [Reply("dm", node, vocab.YOU_ARE_DEAD)]
    if option.next is not None:
        pending.step = option.next
        if pending.mode == "decision":    # after the group's question, your own
            pending.mode = ""             # path continues in private
        elif pending.mode == "scene":
            _hold_voice(world, room, now)  # the voice answered: its clock restarts
        return replies + _enter_step(world, node, char, graph, pending)

    world.pending.pop(node, None)         # the interaction ends here...
    if pending.mode == "scene":
        _end_scene(world, room)
    if option.move_to:                    # ...walking where the choice leads,
        replies += _relocate(world, node, char, option.move_to)
    if option.prologue:                   # ...by handing off to a prologue,
        return replies + start_prologue(world, node, char, option.prologue)
    if option.enter:                      # ...by walking through the hook,
        return replies + _admit(world, node, char, option)
    # ...or by simply being over — always said out loud: on LoRa, silence
    # reads as a lost message and the player re-sends into the void.
    kind, target = _audience(pending, node)
    return replies or [Reply(kind, target, vocab.DIALOGUE_OVER)]


def _relocate(world: WorldState, node: str, char: Character, dest: str) -> list[Reply]:
    """A choice's `move_to`: walk the chooser there, openly — announced like
    `ir`, the destination's fight joined, the new room shown. Only to a room
    that is live for them now (an adventure's current chapter, or the world)."""
    if dest not in world.locations_for(char) or dest == char.location:
        return []
    if stealth.is_trapped(char):
        return [Reply("dm", node, vocab.CANT_MOVE_TRAPPED)]
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        # Same rule as `ir` and dialogue doors: leaving mid-melee would keep
        # the chooser in this room's turn order from another room.
        return [Reply("dm", node, vocab.CANT_MOVE_IN_COMBAT)]
    origin = char.location
    char.location = dest
    char.drop_stealth()
    replies = [Reply("channel", origin, vocab.LEAVES.format(name=char.name)),
               Reply("channel", dest, vocab.ARRIVES.format(name=char.name))]
    replies += combat.join_if_fighting(world, node, char)
    replies.append(Reply("dm", node, render.look_text(world, node, char)))
    return replies


def reminder(world: WorldState, node: str) -> list[Reply]:
    """The open question, put back in front of a player who looked away
    (checked their sheet mid-conversation): who they're talking to, and the
    same options, numbered as before."""
    pending = world.pending.get(node)
    graph = _graph_of(world, pending) if isinstance(pending, PendingDialogue) else None
    if graph is None or pending.step not in graph.steps:
        return []
    if pending.kind == "npc":
        npc = world.npcs.get(pending.source)
        who = npc.name if npc else pending.source
    else:
        adventure = world.adventures.get(pending.source)
        who = adventure.title if adventure else pending.source
    step = graph.steps[pending.step]
    return [Reply("dm", node, vocab.STILL_TALKING.format(who=who)),
            Reply("dm", node, options_block(step, pending.shown), block=True)]


def close(world: WorldState, node: str) -> None:
    """End `node`'s open conversation, if any — and the public scene with
    it when they held the voice (else the room's clock would linger)."""
    pending = world.pending.pop(node, None)
    if isinstance(pending, PendingDialogue) and pending.mode == "scene":
        _end_scene(world, pending.location)


def cancel_if_left(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Called after a move: walking away from a room-bound dialogue ends it."""
    pending = world.pending.get(node)
    if (isinstance(pending, PendingDialogue) and pending.location
            and char.location != pending.location):
        world.pending.pop(node, None)
        if pending.mode == "scene":
            _end_scene(world, pending.location)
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
                  rolled: dict[str, int] | None = None,
                  public_room: str | None = None) -> list[Reply]:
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
    # In a public scene the narration is the room's; keys and membership
    # confirmations below stay private whatever the scene.
    kind, target = ("channel", public_room) if public_room else ("dm", node)
    replies = [Reply(kind, target, "  ".join(parts))] if parts else []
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


def apply_block(world: WorldState, node: str, char: Character,
                option: InteractionOption) -> list[Reply]:
    """Apply a content block that speaks the option vocabulary outside a
    dialogue (an adventure's `[abandon]`)."""
    return _apply_option(world, node, char, option)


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
