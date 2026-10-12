"""The generic interaction walker: NPC dialogue, parleys and adventure entry
prologues.

One primitive serves four uses — character creation, the tutorial, an
adventure's entry prologue and NPC dialogue (creation keeps its own wrapper in
`creation.py` because it builds a character that doesn't exist yet; everything
that walks a *live* character through a graph lives here). A step's prompt and
its visible options go out by DM; the player answers with a number; effects
apply immediately; an ending option may admit the player into an adventure
**through its hook** — the walker calls `admit`, which still checks the entry
conditions, so content cannot bypass the gate and no `unirse` command exists.

Conditions gate what an option *shows*, per player, evaluated by the same
evaluator as entry hooks and quest objectives (`WorldState.condition_met`,
over the grammar in engine/conditions.py; unknown = false, so aspirational
content never fires by accident). The indices actually shown are remembered
on the pending state, so the player's numbered answer maps onto what they saw
even if their state shifted between prompt and reply.

An NPC talk is bound to the room it began in — walking away ends it. That is
presence-as-authorization applied to conversation: you talk to who is where
you are.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import (combat, grants, movement, names, quests, render, secret_channels,
               settlements, stealth, vocab)
from .model import CREATURE_RETREATS, Interaction, InteractionOption, InteractionStep, Npc
from .render import format_effects
from .reply import Reply
from .state import (
    DIALOGUE_NPC, DIALOGUE_PARLEY, DIALOGUE_PROLOGUE, MODE_DECISION, MODE_PRIVATE,
    MODE_SCENE, Character, PendingDialogue, WorldState, missing_items, roll_effects,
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

# Every conversation offers «9) Terminar» as its last option (Marco,
# 2026-09-25): the player can always walk away — the game's pace is relaxed,
# no question traps you. 9, not 0, so it reads last; the loader caps a step
# at 8 options so it never collides with a real one.
LEAVE_CHOICE = 9
MAX_OPTIONS = LEAVE_CHOICE - 1


def options_block(step: InteractionStep, shown: list[int], *, leave: bool = True) -> str:
    """The visible options, numbered as the player will answer — plus the
    engine's own way out, last (creation passes leave=False: it is not a
    conversation, and a half-made character has nowhere to walk to)."""
    lines = [f"{n}) {option_label(step.options[i])}" for n, i in enumerate(shown, start=1)]
    if leave and shown:
        lines.append(f"{LEAVE_CHOICE}) {vocab.OPTION_LEAVE}")
    return "\n".join(lines)


def option_label(option: InteractionOption) -> str:
    """An option as listed: its text, plus the stat a check rolls — the
    player sees the risk before choosing («Intimidarlo (ATQ)»)."""
    if option.check_you:
        return f"{option.text} ({vocab.STAT_LABELS[option.check_you]})"
    return option.text


def step_replies(node: str, step: InteractionStep, shown: list[int],
                 lead: str = "", *, kind: str = "dm", target: str = "",
                 leave: bool = True, again: bool = False) -> list[Reply]:
    """A step as two messages: the narrative (anything leading in + the
    prompt), then the option list as one unsplittable block — delivery keeps
    it whole and sends it last, so a player never decides on half a list.
    Addressed to the player by DM, or (a public scene) to the room."""
    target = target or node
    # `again`: the same question is still open (an option looped back to its
    # own step) — the answer and the list, not the question once more
    # (playtest 2026-09-25: Mira repeated «Última lección…» after each one).
    prompt = lead if again else (f"{lead}\n{step.prompt}" if lead else step.prompt)
    replies = [Reply(kind, target, prompt)] if prompt else []
    opts = options_block(step, shown, leave=leave)
    if opts:
        replies.append(Reply(kind, target, opts, block=True))
    return replies


def _audience(pending: PendingDialogue, node: str) -> tuple[str, str]:
    """Where a dialogue's narration goes: the room for a public scene, else
    the player's DM (a decision's personal outcome stays personal too)."""
    if pending.mode == MODE_SCENE:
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
    npc = _counterpart(world, char, query)
    if npc is None:
        return [Reply("dm", node, vocab.NO_NPC.format(npc=query))]
    if npc.kind == DIALOGUE_PARLEY:
        if npc.dialogue is None:
            return [Reply("dm", node, vocab.CREATURE_SILENT.format(name=npc.name))]
        fight = world.combats.get(char.location)
        if fight is not None and fight.adventure == char.adventure:
            return [Reply("dm", node, vocab.PARLEY_IN_COMBAT.format(name=npc.name))]
    mode = MODE_PRIVATE
    if public:
        inst = world.instance_for(char)
        if inst is None or char.location not in inst.locations():
            return [Reply("dm", node, vocab.SCENE_ONLY_ADVENTURE.format(npc=npc.id))]
        if npc.private:
            return [Reply("dm", node, vocab.SCENE_PRIVATE_NPC.format(name=npc.name))]
        mine = world.pending.get(node)
        if (isinstance(mine, PendingDialogue) and mine.source == npc.id
                and mine.location == char.location and mine.mode in (MODE_SCENE, MODE_DECISION)):
            # Already in it (a decision waiting, or holding the voice): put the
            # question back in front of them, privately — never re-open the
            # scene and re-broadcast it to the whole room.
            return repeat_question(world, node)
        speaker = scene_speaker(world, char.location)
        if speaker is not None and speaker != node:
            return _join_scene(world, node, char, speaker, now)
        mode = MODE_SCENE
        _hold_voice(world, char.location, now)
    # Speaking up on the room's channel is acting in public: a hidden
    # speaker steps out first, like `!atacar` (and so is counted in the
    # group's decision, which skips whoever is still hiding). Addressing a
    # creature gives you away too, whatever the medium.
    revealed = (stealth.reveal(world, node, char)
                if mode == MODE_SCENE or npc.kind == DIALOGUE_PARLEY else [])
    intro = npc.name if not npc.description else f"{npc.name}: {npc.description}"
    return revealed + _enter_step(world, node, char, npc.dialogue, PendingDialogue(
        kind=npc.kind, source=npc.id, step="", location=char.location, mode=mode),
        header=intro)


@dataclass(frozen=True)
class _Counterpart:
    """Who a conversation is with: an NPC, a creature of your adventure (a
    parley), or — for a prologue — the adventure itself."""
    kind: str                     # one of state.DIALOGUE_KINDS
    id: str
    name: str
    description: str
    dialogue: Interaction | None  # None: a creature with nothing to say
    private: bool = False

    @classmethod
    def of_npc(cls, npc: Npc) -> _Counterpart:
        return cls(DIALOGUE_NPC, npc.id, npc.name, npc.description, npc.dialogue, npc.private)


def _counterpart(world: WorldState, char: Character, query: str) -> _Counterpart | None:
    """Resolve `hablar <query>` to someone standing where you are: an NPC
    first, else a live creature of your adventure (Marco, 2026-09-25)."""
    present = world.npcs_for(char)
    npc_id = names.find(query, [(n.id, n.name) for n in present])
    npc = next((n for n in present if n.id == npc_id), None)
    if npc is not None:
        return _Counterpart.of_npc(npc)
    inst = world.instance_for(char)
    if inst is None:
        return None
    here = {mid: m for mid, m in inst.monsters.items()
            if m.alive and m.location == char.location}
    mid = names.find(query, [(m_id, m.name) for m_id, m in here.items()])
    if mid is None:
        return None
    return _Counterpart(DIALOGUE_PARLEY, mid, here[mid].name, "", inst.adventure.parleys.get(mid))


def _counterpart_of(world: WorldState, pending: PendingDialogue) -> _Counterpart | None:
    """Who an open conversation is with — its name and its graph resolved in
    one place (None: content changed underneath it)."""
    if pending.kind == DIALOGUE_NPC:
        npc = world.npcs.get(pending.source)
        return _Counterpart.of_npc(npc) if npc else None
    if pending.kind == DIALOGUE_PARLEY:
        # The creature's talk lives in the running adventure that placed it.
        inst = world.instance_with_parley(pending.source)
        if inst is None:
            return None
        creature = inst.monsters.get(pending.source)
        return _Counterpart(DIALOGUE_PARLEY, pending.source,
                            creature.name if creature else pending.source, "",
                            inst.adventure.parleys[pending.source])
    adventure = world.adventures.get(pending.source)
    if adventure is None:
        return None
    return _Counterpart(DIALOGUE_PROLOGUE, adventure.id, adventure.title, "",
                        adventure.prologue)


def _graph_of(world: WorldState, pending: PendingDialogue) -> Interaction | None:
    """The graph a pending dialogue is walking (npc, parley, prologue)."""
    other = _counterpart_of(world, pending)
    return other.dialogue if other else None


def current_step(world: WorldState, pending: PendingDialogue) -> InteractionStep | None:
    """The step an open dialogue stands on — None when content changed
    underneath it (its graph, or the step, is gone)."""
    graph = _graph_of(world, pending)
    return graph.steps.get(pending.step) if graph else None


def option_number(world: WorldState, node: str, prefix: str) -> int:
    """The number `node` would answer to pick the visible option whose text
    starts with `prefix` — for scripts and tests, which read the choice off
    the list like a player does instead of hard-coding a number that shifts
    whenever content adds or gates an option."""
    pending = world.pending.get(node)
    step = current_step(world, pending) if isinstance(pending, PendingDialogue) else None
    if step is None:
        raise ValueError(f"{node} has no open dialogue to answer")
    for number, index in enumerate(pending.shown, start=1):
        if step.options[index].text.startswith(prefix):
            return number
    visible = [step.options[i].text for i in pending.shown]
    raise ValueError(f"{node} sees no option starting {prefix!r} on step "
                     f"{pending.step!r} (visible: {visible})")


def _who(world: WorldState, pending: PendingDialogue) -> str:
    """The name of whoever (or whatever) a conversation is with."""
    other = _counterpart_of(world, pending)
    return other.name if other else pending.source


def _present(world: WorldState, char: Character, pending: PendingDialogue) -> bool:
    """Whether the one you were talking to still stands where you are."""
    if pending.kind == DIALOGUE_NPC:
        return any(n.id == pending.source for n in world.npcs_for(char))
    if pending.kind == DIALOGUE_PARLEY:
        inst = world.instance_for(char)
        creature = inst.monsters.get(pending.source) if inst else None
        return creature is not None and creature.alive and creature.location == char.location
    return True


# --- public scenes ------------------------------------------------------

def scene_speaker(world: WorldState, room: str) -> str | None:
    """Who holds the voice of the public scene in `room`, if one is open.

    A speaker moved away by something that fires no dialogue hook (a chapter
    transition, being sent home, abandoning, dying) leaves a stale scene
    behind: it is dropped here, on sight, so nobody "listens" to a ghost or
    inherits a conversation from a run of the adventure that is over."""
    speaker, stale = None, []
    for n, p in world.pending.items():
        if not (isinstance(p, PendingDialogue) and p.mode == MODE_SCENE and p.location == room):
            continue
        char = world.characters.get(n)
        if (char is not None and char.alive and char.location == room
                and _present(world, char, p)):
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
        return repeat_question(world, node), []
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
            and pending.mode in (MODE_SCENE, MODE_DECISION)):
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
                                           mode=MODE_DECISION)
        if n != node:
            # Also by DM: a player reading only their messages (the T-Deck's
            # easier view) must know a decision is waiting on them.
            replies += [Reply("dm", n, vocab.DECISION_WAITING.format(
                            who=_who(world, pending))),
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
        kind=DIALOGUE_PROLOGUE, source=adventure_id, step="", location=char.location),
        header=adventure.title)


def _door_refusal(world: WorldState, node: str, char: Character,
                  adventure_id: str) -> list[Reply] | None:
    """Why entry cannot happen right now — or None if the door would open.

    Mirrors `admit`'s own refusals so a player is told *before* anything is
    granted or walked, and mid-adventure members can't be led into another
    adventure (membership is exclusive)."""
    # A door is movement too: the cage holds, and no slipping out a side door
    # mid-melee (a re-door admission would leave the member in the old
    # room's turn order — an unendable cross-room fight).
    refusal = movement.blocked(world, node, char)
    if refusal:
        return refusal
    if char.adventure and char.adventure != adventure_id:
        return [Reply("dm", node, vocab.ALREADY_INSIDE)]
    if not world.may_enter(node, adventure_id):
        return [Reply("dm", node, vocab.ENTRY_LOCKED)]
    if adventure_id not in world.running and len(world.running) >= world.max_running:
        return [Reply("dm", node, vocab.NO_ADVENTURE_SLOT)]
    return None


def _enter_step(world: WorldState, node: str, char: Character, graph: Interaction,
                pending: PendingDialogue, *, header: str = "",
                again: bool = False) -> list[Reply]:
    """Stand the player on a step (the graph's start, or a `next`): compute what
    they see, remember it, and prompt them — or end if nothing is visible."""
    step = graph.steps[pending.step or graph.start]
    shown = visible_options(world, step, char)
    kind, target = _audience(pending, node)
    if not shown:
        # Every option is condition-hidden: a dead end for THIS character.
        # Ending politely beats trapping them in an unanswerable prompt.
        _drop(world, node, pending)
        return [Reply(kind, target, vocab.DIALOGUE_OVER)]
    if pending.mode == MODE_SCENE and step.decision:
        pending.step = step.id
        return _open_decision(world, node, char, pending, step, header)
    pending.step, pending.shown = step.id, shown
    world.pending[node] = pending
    return step_replies(node, step, shown, lead=header, kind=kind, target=target,
                        again=again)


# --- advancing ----------------------------------------------------------

def advance_dialogue(world: WorldState, node: str, text: str, *,
                     now: float = 0.0) -> list[Reply]:
    """Route a player's answer (a DM, or `!n` in a scene) into their dialogue.

    Whatever path ends the conversation, its audience gets `[fin]` last: on
    LoRa a conversation that just stops reads like a lost message (Marco,
    2026-09-25 — answering «2» to Mira ended it without a word)."""
    before = world.pending[node]
    replies = _advance(world, node, text, now)
    if not isinstance(world.pending.get(node), PendingDialogue) \
            and not any(r.text.endswith(vocab.END_MARK) for r in replies):
        kind, target = _audience(before, node)
        replies.append(Reply(kind, target, vocab.END_MARK))
    return replies


def _advance(world: WorldState, node: str, text: str, now: float) -> list[Reply]:
    """One answer: is the conversation still on, is the answer the way out or
    a listed number — then that choice."""
    pending = world.pending[node]
    char = world.characters.get(node)
    gone = _conversation_gone(world, node, char, pending)
    if gone is not None:
        return gone
    graph = _graph_of(world, pending)
    if graph is None or pending.step not in graph.steps:
        world.pending.pop(node, None)     # content changed underneath (restore validates,
        return [Reply("dm", node, vocab.DIALOGUE_OVER)]   # but belt and braces)
    step = graph.steps[pending.step]
    tokens = text.split()
    if tokens and tokens[0] == str(LEAVE_CHOICE):
        return _walk_away(world, node, char, pending)
    idx = parse_choice(text, len(pending.shown))
    if idx is None:
        return [Reply("dm", node, vocab.INVALID_CHOICE)]
    return _choose(world, node, char, pending, graph, step,
                   step.options[pending.shown[idx]], now)


def _conversation_gone(world: WorldState, node: str, char: Character | None,
                       pending: PendingDialogue) -> list[Reply] | None:
    """Why this conversation can't take an answer any more — its speaker
    dead, or no longer with whoever they were talking to — having ended it;
    None when it goes on."""
    if char is None or not char.alive:
        world.pending.pop(node, None)     # the conversation died with them
        return [Reply("dm", node, vocab.YOU_ARE_DEAD)]
    if pending.location and char.location != pending.location:
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]
    if not _present(world, char, pending):
        # The room-id check above is a bare string compare, and chapter
        # transitions / send_home can relocate a character into a room that
        # *shares* the old id without any cancel hook firing. The invariant
        # that actually matters is "the NPC is standing where you are" — so
        # re-check presence itself, whatever moved whom.
        world.pending.pop(node, None)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]
    return None


def _walk_away(world: WorldState, node: str, char: Character,
               pending: PendingDialogue) -> list[Reply]:
    """The way out the engine always offers. Walking away is free today;
    whether some questions should cost something to leave is open."""
    _drop(world, node, pending)
    npc = world.npcs.get(pending.source) if pending.kind == DIALOGUE_NPC else None
    farewell = npc.farewell if npc else ""
    if pending.mode == MODE_SCENE:
        said = vocab.SCENE_ENDED.format(name=char.name)
        return [Reply("channel", pending.location,
                      f"{farewell}\n{said}" if farewell else said)]
    return [Reply("dm", node, f"{farewell} {vocab.END_MARK}" if farewell
                  else vocab.DIALOGUE_ENDED)]


def _choose(world: WorldState, node: str, char: Character, pending: PendingDialogue,
            graph: Interaction, step: InteractionStep, option: InteractionOption,
            now: float) -> list[Reply]:
    """A listed option picked: the purse and the pack, the check and the door
    decide whether it happens at all; then its consequences, and the talk
    goes on (`next`) or ends."""
    # Marco's rule: no transaction takes more than you have. The purse and
    # pack checks run before ANY consequence — no flags, no ending, no door —
    # and the dialogue stays on this step so the player can retry or pick
    # otherwise.
    rolled = roll_effects(option.effects, world.dialogue_rng()) if option.effects else {}
    if char.gold + rolled.get("gold", 0) < 0:
        return [Reply("dm", node, vocab.CANT_AFFORD.format(
            cost=-rolled["gold"], gold=char.gold))]
    # Items are paid like gold (the barter: water for coconuts): all of
    # them, copies counted.
    missing = missing_items(char.inventory, option.take_items)
    if missing:
        return [Reply("dm", node, render.missing_items_text(world.campaign.items, missing))]

    checked = ""
    if option.check_you:
        stat = vocab.STAT_LABELS[option.check_you]
        if not _check_passes(world, char, pending.source, option):
            return _failed_check(world, node, char, pending, graph, option, stat, now)
        checked = vocab.CHECK_OK.format(stat=stat)

    gate_lines, gate_replies = None, []
    if option.enter or option.prologue:
        # A placing ending grants nothing until the door is known to open —
        # otherwise a failed entry (slot taken meanwhile) would hand out the
        # option's items/effects and let a retry collect them again. Flags and
        # membership DO apply first: the very option may raise the flag — or
        # join the faction — that is its own key ("enroll and enter").
        # Items and effects are the opposite: they may BE what the door reads
        # (`has.llave`), so they are paid only once through (see below).
        world.pending.pop(node, None)
        gate_lines, gate_replies = _gate_effects(world, node, char, option)
        refusal = _door_refusal(world, node, char, option.enter or option.prologue)
        if refusal:
            # The door stayed shut but the gate effects stand (entry deferred,
            # membership kept) — and anything that changed must be SAID: on
            # LoRa, a player silently enrolled would first learn it from
            # `estado`, which reads as a bug, not a story. Their new faction's
            # settlement keys travel with the membership, door or no door.
            if gate_lines:
                refusal.insert(0, Reply("dm", node, "  ".join(gate_lines)))
            return gate_replies + refusal

    origin = char.location
    door: list[Reply] = []
    if option.enter:
        # Admission BEFORE the option's items and effects (review 2026-09-30):
        # handing over the key first would shut the very door it opens.
        admitted, door = _through_the_door(world, node, char, pending, option, now)
        if not admitted:
            said = [Reply("dm", node, "  ".join(gate_lines))] if gate_lines else []
            return gate_replies + said + door
        if not char.alive:
            # The creature's parting strike (a parley ending that `attacks`)
            # killed them at the door: the choice stops at the death — no
            # payment, no reward, and the door's own replies tell it.
            world.pending.pop(node, None)
            return gate_replies + door

    # The option applied — told to the room in a public scene, and, at a
    # group decision, what each one chose (group drama, by default).
    room = pending.location
    applied = _apply_option(world, node, char, option, gate_lines=gate_lines, rolled=rolled,
                            public_room=room if pending.mode == MODE_SCENE else None,
                            here=origin)
    if pending.mode == MODE_DECISION and not step.private_choice:
        applied.insert(0, Reply("channel", room, vocab.DECISION_CHOICE.format(
            name=char.name, choice=option.text)))
    replies = gate_replies + applied
    if checked:
        kind, target = _audience(pending, node)
        replies.insert(0, Reply(kind, target, checked))
    # Defensive only: out of a fight a grant never kills (engine/grants.py
    # floors hp and max_hp at 1) — but a corpse must never be walked on.
    if not char.alive:
        world.pending.pop(node, None)
        return replies + [Reply("dm", node, vocab.YOU_ARE_DEAD)]
    if option.next is not None:
        return replies + _continue_to(world, node, char, pending, graph, option.next, now)
    if option.enter:                      # already through: the arrival follows the payment
        return replies + door
    return _end_on_choice(world, node, char, pending, option, replies, now)


def _continue_to(world: WorldState, node: str, char: Character, pending: PendingDialogue,
                 graph: Interaction, next_step: str, now: float) -> list[Reply]:
    """The talk goes on to `next_step`: after a group decision the chooser's
    own path continues in private; in a public scene the voice answered, so
    its clock restarts. Then the step is put to the player — only its
    options when it loops back onto itself (`again`)."""
    again = next_step == pending.step
    pending.step = next_step
    if pending.mode == MODE_DECISION:     # after the group's question, your own
        pending.mode = MODE_PRIVATE       # path continues in private
    elif pending.mode == MODE_SCENE:
        _hold_voice(world, pending.location, now)  # the voice answered: its clock restarts
    return _enter_step(world, node, char, graph, pending, again=again)


def _end_on_choice(world: WorldState, node: str, char: Character, pending: PendingDialogue,
                   option: InteractionOption, replies: list[Reply], now: float) -> list[Reply]:
    """End the interaction on the chosen option, after `replies` (what the
    choice already said): the conversation is dropped, and it ends here...
    (an `enter` ending walks through the hook before its consequences —
    `_through_the_door`)."""
    replies += _leave_talk(world, node, char, pending, option, now)
    if option.prologue:                   # ...by handing off to a prologue,
        return replies + start_prologue(world, node, char, option.prologue)
    # ...or by simply being over — always said out loud: on LoRa, silence
    # reads as a lost message and the player re-sends into the void.
    kind, target = _audience(pending, node)
    return replies or [Reply(kind, target, vocab.DIALOGUE_OVER)]


def _leave_talk(world: WorldState, node: str, char: Character, pending: PendingDialogue,
                option: InteractionOption, now: float) -> list[Reply]:
    """How every ending leaves the talk: the conversation is dropped, the
    creature leaves or lunges, and the player walks where the choice leads."""
    _drop(world, node, pending)
    replies: list[Reply] = []
    if option.creature:
        replies += _creature_acts(world, node, char, pending.source, option.creature, now)
    if option.move_to:
        replies += movement.relocate(world, node, char, option.move_to)
    return replies


def _through_the_door(world: WorldState, node: str, char: Character,
                      pending: PendingDialogue, option: InteractionOption,
                      now: float) -> tuple[bool, list[Reply]]:
    """An `enter` ending, up to the arrival: the talk is left and the player
    admitted — BEFORE the option's items and effects apply (the caller pays
    them once this returns True). Returns (admitted, what to tell after
    the choice's narration)."""
    replies = _leave_talk(world, node, char, pending, option, now)
    admitted, said = _admit(world, node, char, option)
    return admitted, replies + said


def _check_passes(world: WorldState, char: Character, creature_id: str,
                  option: InteractionOption) -> bool:
    """The opposed roll of a parley option: your stat against the
    creature's, drawn from the seeded dialogue stream."""
    inst = world.instance_for(char)
    creature = inst.monsters.get(creature_id) if inst else None
    theirs = getattr(creature, option.check_vs, 0) if creature else 0
    yours = world.stat_of(char, option.check_you)     # with what they wear
    return stealth.opposed_check(world.dialogue_rng().randint(1, 100), yours, theirs)


def _failed_check(world: WorldState, node: str, char: Character, pending: PendingDialogue,
                  graph: Interaction, option: InteractionOption, stat: str,
                  now: float) -> list[Reply]:
    """A check that failed: none of the option's consequences — its
    `fail_lore`, then its `fail_next` step, or the end of the talk (and
    whatever `fail_creature` the creature does about it)."""
    kind, target = _audience(pending, node)
    said = vocab.CHECK_FAIL.format(stat=stat)
    replies = [Reply(kind, target, f"{option.fail_lore}  {said}" if option.fail_lore else said)]
    if option.fail_next is not None:
        pending.step = option.fail_next
        return replies + _enter_step(world, node, char, graph, pending)
    _drop(world, node, pending)
    if option.fail_creature:
        replies += _creature_acts(world, node, char, pending.source, option.fail_creature, now)
    return replies


def _creature_acts(world: WorldState, node: str, char: Character, creature_id: str,
                   what: str, now: float) -> list[Reply]:
    """The end of a parley, from the creature's side: it leaves the room (no
    fight, no kill — and no `defeated.*`), or it strikes first."""
    inst = world.instance_for(char)
    creature = inst.monsters.get(creature_id) if inst else None
    if creature is None or not creature.alive:
        return []
    if what == CREATURE_RETREATS:
        del inst.monsters[creature_id]
        return [Reply("channel", char.location, vocab.CREATURE_RETREATS.format(
            name=creature.name))]
    return combat.pounce(world, node, char, creature_id, now)


def repeat_question(world: WorldState, node: str) -> list[Reply]:
    """The open question, put back in front of a player who looked away
    (checked their sheet mid-conversation): who they're talking to, and the
    same options, numbered as before."""
    pending = world.pending.get(node)
    step = current_step(world, pending) if isinstance(pending, PendingDialogue) else None
    if step is None:
        return []
    return [Reply("dm", node, vocab.STILL_TALKING.format(who=_who(world, pending))),
            Reply("dm", node, options_block(step, pending.shown), block=True)]


def already_talking_to(world: WorldState, node: str, char: Character, query: str) -> bool:
    """Whether `query` names whoever this player is already talking to, here."""
    pending = world.pending.get(node)
    if not (isinstance(pending, PendingDialogue)
            and pending.kind in (DIALOGUE_NPC, DIALOGUE_PARLEY)
            and pending.location == char.location):
        return False
    other = _counterpart(world, char, query)
    return other is not None and other.kind == pending.kind and other.id == pending.source


def end_conversation(world: WorldState, node: str) -> None:
    """End `node`'s open conversation, if any."""
    pending = world.pending.get(node)
    if isinstance(pending, PendingDialogue):
        _drop(world, node, pending)


def _drop(world: WorldState, node: str, pending: PendingDialogue) -> None:
    """Take `node` out of its conversation — and end the public scene with
    it when `pending` held the voice (else the room's clock would linger)."""
    world.pending.pop(node, None)
    if pending.mode == MODE_SCENE:
        _end_scene(world, pending.location)


def cancel_if_left(world: WorldState, node: str, char: Character) -> list[Reply]:
    """Called after a move: walking away from a room-bound dialogue ends it."""
    pending = world.pending.get(node)
    if (isinstance(pending, PendingDialogue) and pending.location
            and char.location != pending.location):
        end_conversation(world, node)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)]
    return []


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
                  public_room: str | None = None,
                  here: str | None = None) -> list[Reply]:
    """One choice's immediate consequences: flags, items, quest, stat effects,
    lore — and, when the content asked for witnesses, a public announcement.

    Unlike creation (which defers its rolls to finalize and replays them from
    the character seed), a live character's effects apply now, each choice
    drawing from its own seeded stream (`dialogue_rng`). `gate_lines` is set
    when a placing ending already ran `_gate_effects` before its door check —
    the lines are kept, the effects are not re-applied. `here` is the room
    the choice was made in, when the player has walked on since (an `enter`
    ending is admitted before it pays): its `announce` is heard there."""
    if gate_lines is not None:
        # A placing ending already ran the gate: its keys traveled with it.
        faction_lines, joined_replies = gate_lines, []
    else:
        faction_lines, joined_replies = _gate_effects(world, node, char, option)
    # Only a non-dialogue block ([abandon]) can owe: a dialogue checked the purse.
    owed, taken_off = grants.apply(world, char, option, rolled=rolled)
    parts = []
    if option.lore:
        parts.append(option.lore)
    if option.effects:
        parts.append(f"({format_effects(option.effects)})")
    if owed:
        parts.append(vocab.IN_DEBT.format(amount=owed))
    if option.take_items:
        given = ", ".join(render.item_refs(world.campaign.items, option.take_items))
        parts.append(vocab.GAVE.format(items=given))
    if option.give_items:
        received = ", ".join(render.item_refs(world.campaign.items, option.give_items))
        parts.append(vocab.RECEIVED.format(items=received))
    if taken_off:
        parts.append(vocab.TAKEN_OFF.format(
            items=", ".join(render.item_refs(world.campaign.items, taken_off))))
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
    witnesses = here or char.location
    if option.announce and witnesses:
        # The one crack of publicity in an otherwise private dialogue: the
        # room witnesses exactly the line the content chose, nothing more.
        replies.append(Reply("channel", witnesses, option.announce))
    if option.give_quest:
        replies += quests.grant(world, node, char, option.give_quest)
    return replies


def apply_block(world: WorldState, node: str, char: Character,
                option: InteractionOption) -> list[Reply]:
    """Apply a content block that speaks the option vocabulary outside a
    dialogue (an adventure's `[abandon]`)."""
    return _apply_option(world, node, char, option)


def _admit(world: WorldState, node: str, char: Character,
           option: InteractionOption) -> tuple[bool, list[Reply]]:
    """An ending that walks the player through an adventure's hook: whether
    they got in, and the arrival (or the refusal) to tell.

    `admit` re-checks the entry conditions — content cannot bypass the gate.
    The caller already ran `_door_refusal`, so a None here is a race we don't
    expect; still, tell the player rather than fall silent."""
    origin = char.location                    # the world room being left behind
    inst = world.admit(node, option.enter, at=option.at or None)
    if inst is None:
        refusal = _door_refusal(world, node, char, option.enter)
        return False, refusal or [Reply("dm", node, vocab.NO_ADVENTURE_SLOT)]
    chapter = inst.chapter()
    # Entry moves rooms like `ir` does — but a re-door into the very room a
    # member already stands in leaves nowhere, so no departure is announced.
    left = origin if origin != char.location else ""
    replies = movement.announce_move(char, left, char.location)
    replies += combat.join_if_fighting(world, node, char)
    banner = f"{chapter.title}: {chapter.description}"
    replies.append(Reply("dm", node, f"{banner}\n{render.look_text(world, node, char)}"))
    return True, replies


# --- shared with the creation flow -------------------------------------

def parse_choice(text: str, count: int) -> int | None:
    """Parse a 1-based menu choice into a 0-based index, or None if invalid."""
    tokens = text.split()
    if not tokens or not tokens[0].isdecimal():   # isdecimal(): exactly what int() accepts
        return None
    n = int(tokens[0])
    return n - 1 if 1 <= n <= count else None
