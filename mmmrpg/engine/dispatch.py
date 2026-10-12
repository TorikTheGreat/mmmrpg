"""The dispatcher: turn an incoming message into state changes and replies.

This is where the engine and the transport meet. `handle_message` is pure —
it takes the world plus one incoming message and returns the replies to send;
it never touches the transport itself (so it's trivially testable). `pump`
wires it to a transport for a real loop.

Two cross-cutting rules live here:
  - **Presence as authorization:** a command issued *on a channel* only
    counts if the sender's character is actually in that location.
  - **Reply routing:** personal answers (status, inventory, errors from a DM)
    go back by DM; a bad command typed on a channel is answered on that
    channel where the player will see it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from . import (abandon, combat, commands, creation, interaction, items, movement, names,
               quests, raids, render, secret_channels, story, vocab)
from .commands import Command
from .message import Message
from .reply import Reply
from .state import STAGE_DESCRIBE, Character, PendingCreation, WorldState


def handle_message(world: WorldState, msg: Message, now: float = 0.0) -> list[Reply]:
    """Process one incoming message and return the replies to send.

    The order is the rule: `!!` first (it stands for another message), then
    an answer to a room's public conversation, then `repetir` (before any
    flow claims the text), then an open flow's answer, then a command."""
    # Blocked nodes are ignored outright — no reply, no state change. Silence
    # is deliberate: an answer would hand a spammer an amplifier (every probe
    # costs us airtime) and confirm the block is working. The list itself is
    # host config (see WorldState.blocked); the gate lives here so the game
    # state is protected no matter which transport delivered the message.
    if msg.sender in world.blocked:
        return []
    if (msg.text or "").strip() == commands.RERUN_LAST:
        return _rerun_last(world, msg, now)
    if msg.kind == "channel":
        answered = _room_answer(world, msg, now)
        if answered is not None:
            return answered
    parsed = commands.parse_command(msg.text, source=msg.kind)
    if _asks_for_resend(world, msg, parsed):
        return _resend(world, msg)
    if msg.kind == "dm" and msg.sender in world.pending:
        return _answer_flow(world, msg, parsed, now)
    return _run_command(world, msg, parsed, now)


def _rerun_last(world: WorldState, msg: Message, now: float) -> list[Reply]:
    """`!!`: the last command this player sent the same way (channel or DM),
    replayed as if typed now, so every gate (turn, presence, medium) judges
    it fresh — on a channel, in whatever room the player is in NOW."""
    if msg.sender not in world.characters or isinstance(
            world.pending.get(msg.sender), PendingCreation):
        # No character (a stranger — silence, like any anonymous channel
        # command) or mid-creation (where a replay would be read as an
        # answer): nothing here is a command to repeat.
        return [] if msg.kind == "channel" else \
            [Reply("dm", msg.sender, vocab.NOTHING_TO_REPEAT)]
    last = world.last_command.get((msg.sender, msg.kind))
    if last is None:
        return [_reply_to_sender(msg, vocab.NOTHING_TO_REPEAT)]
    return handle_message(world, replace(msg, text=last), now)


def _room_answer(world: WorldState, msg: Message, now: float) -> list[Reply] | None:
    """`!<number>` on a channel: an answer to that room's public scene, or to
    one's own decision there (only the player standing in the room counts).
    None = not such an answer; the message goes on as a command."""
    text = (msg.text or "").strip()
    number = commands.bare_number(text)
    if number is None or not text.startswith(commands.PREFIX):
        return None
    char = world.characters.get(msg.sender)
    if char is None or not char.alive or char.location != msg.channel:
        return None
    answered = interaction.answer_in_room(world, msg.sender, char, msg.channel, number, now)
    return None if answered is None else answered + aftermath(world)


def _asks_for_resend(world: WorldState, msg: Message, parsed: commands.Parsed) -> bool:
    """`repetir` resends the last DM burst — before any flow claims the text,
    so it works mid-dialogue and before the character exists (creation's
    free-text description stage excepted: there it is prose)."""
    if parsed.tag != commands.COMMAND or parsed.payload.verb != commands.RESEND:
        return False
    pending = world.pending.get(msg.sender)
    return not (isinstance(pending, PendingCreation) and pending.stage == STAGE_DESCRIBE)


def _answer_flow(world: WorldState, msg: Message, parsed: commands.Parsed,
                 now: float) -> list[Reply]:
    """A DM from a player mid-flow (creation, an NPC talk, a prologue) is an
    answer to that flow, not a command — with one escape hatch: during a
    *dialogue* the only valid answers are numbers, so a recognizable command
    ("ir plaza", "estado") is unambiguous (see `_command_mid_dialogue`).
    Creation keeps every DM (its describe stage takes free text)."""
    if isinstance(world.pending[msg.sender], PendingCreation):
        return creation.advance_creation(world, msg.sender, msg.text) + aftermath(world)
    if parsed.tag == commands.COMMAND:
        handled = _command_mid_dialogue(world, msg, parsed.payload, now)
        if handled is not None:
            return handled
    return interaction.advance_dialogue(world, msg.sender, msg.text, now=now) + aftermath(world)


def _command_mid_dialogue(world: WorldState, msg: Message, cmd: Command,
                          now: float) -> list[Reply] | None:
    """A command typed by DM during a dialogue. A read-only look answers and
    keeps the conversation; a command that will actually run ends it and runs
    normally, instead of trapping the player in "pick a number". Only a
    command that will run counts: a channel-only verb typed by DM ("atacar
    goblin") would just be refused, and destroying the player's place in the
    flow for a command that never executes helps no one — None: it is read
    as an answer."""
    node = msg.sender
    if cmd.verb in commands.READ_ONLY:
        # Looking at your own sheet is not walking away: answer, then put the
        # question back in front of the player.
        world.last_command[(node, msg.kind)] = msg.text
        return _dispatch(world, msg, cmd, now) + interaction.repeat_question(world, node)
    char = world.characters.get(node)
    if (cmd.verb == commands.TALK and char is not None
            and interaction.already_talking_to(world, node, char, cmd.arg_text)):
        # «hablar Mira» while talking to Mira: you are already here — the open
        # question again, not a walk-out-and-back-in (playtest 2026-09-25: it
        # restarted her greeting).
        return interaction.repeat_question(world, node)
    if cmd.route != commands.CHANNEL:
        interaction.end_conversation(world, node)
        return [Reply("dm", node, vocab.DIALOGUE_LEFT)] + handle_message(world, msg, now)
    return None


def _run_command(world: WorldState, msg: Message, parsed: commands.Parsed,
                 now: float) -> list[Reply]:
    """What is left once no flow claimed the message: chatter is ignored, a
    parse error is said, a command runs (and is remembered for `!!`)."""
    tag, payload = parsed                      # a Command, or an error's text
    if tag in (commands.CHAT, commands.EMPTY):
        return []                              # not a command — ignore
    if tag == commands.ERROR:
        if commands.bare_number(msg.text) is not None:
            # A bare number answers a question — but none is open for them.
            # Said privately: nothing for the room to hear.
            return [Reply("dm", msg.sender, vocab.NO_OPEN_QUESTION)]
        return [_reply_to_sender(msg, payload)]
    world.last_command[(msg.sender, msg.kind)] = msg.text
    return _dispatch(world, msg, payload, now) + aftermath(world)


def _resend(world: WorldState, msg: Message) -> list[Reply]:
    """`repetir`: the last DM burst, exactly as it went (already packaged)."""
    burst = world.last_burst.get(msg.sender)
    if not burst:
        return [Reply("dm", msg.sender, vocab.NOTHING_TO_REPEAT)]
    return [Reply("dm", msg.sender, packet, packed=True) for packet in burst]


def aftermath(world: WorldState) -> list[Reply]:
    """What a state change may have set in motion, beyond the command itself:
    a story edge firing, quests starting or advancing. Quests run second so an
    objective reading a flag the transition just raised completes in the same
    message — no dangling "one more command" beat."""
    return story.advance_story(world) + quests.advance(world)


def tick(world: WorldState, now: float) -> list[Reply]:
    """Everything that happens with time rather than with a message: combat
    turns expiring, raids passing, a scene's silent voice lapsing — and what
    those set in motion. The ONE composition every loop calls (the host, the
    terminal simulator, the RF scripts); each keeping its own copy is how the
    simulator once missed the scene clock."""
    timed = (combat.tick(world, now) + raids.tick(world, now)
             + interaction.tick_scenes(world, now))
    if timed:
        # Only the ticks mutate between messages: on a quiet second the
        # story/quest sweep has nothing to find, and the host's small
        # computer skips it.
        timed += aftermath(world)
    return timed


def _reply_to_sender(msg: Message, text: str) -> Reply:
    """Answer on the same medium the message arrived by."""
    if msg.kind == "dm":
        return Reply("dm", msg.sender, text)
    return Reply("channel", msg.channel, text)


def _dispatch(world: WorldState, msg: Message, cmd: Command, now: float) -> list[Reply]:
    """Route one parsed command through the gate sequence to its handler.

    The gates run in a deliberate order — reordering them changes the game:
    help first (always available, even to the dead and the unborn), then
    `crear` (how you get or replace a character), then no-character, then the
    single dead-character gate (why individual handlers never check hp), then
    the medium check, then presence-as-authorization. Only then does a verb
    reach its handler.
    """
    node = msg.sender
    char = world.characters.get(node)

    # Help is always available, on any medium.
    if cmd.verb == commands.HELP:
        return _handle_help(world, msg, cmd, char)

    # `crear` is how you get — or, once dead, replace — a character.
    if cmd.verb == commands.CREATE:
        return _handle_create(world, msg, cmd, char)

    # No character yet: prompt to create on DM; ignore anonymous channel commands
    # (so a bystander never gets an unsolicited DM).
    if char is None:
        return [Reply("dm", node, vocab.NO_CHARACTER)] if msg.kind == "dm" else []

    # A dead character ignores every action — the player is expected to `crear`
    # a new one. This single gate is why individual actions don't check hp.
    if not char.alive:
        return [Reply("dm", node, vocab.YOU_ARE_DEAD)] if msg.kind == "dm" else []

    # A verb must arrive on its expected medium (channel vs DM).
    if not _route_ok(cmd.route, msg.kind):
        return _wrong_medium(msg, cmd)

    # Presence as authorization: acting on a channel requires being there.
    if msg.kind == "channel" and char.location != msg.channel:
        return []

    handler = _HANDLERS.get(cmd.verb)
    if handler is None:
        return [_reply_to_sender(msg, vocab.NOT_IMPLEMENTED.format(verb=cmd.keyword))]
    return handler(world, node, char, cmd, now)


def _handle_create(world: WorldState, msg: Message, cmd: Command,
                   char: Character | None) -> list[Reply]:
    """`crear`: get a character, or replace a dead one. A live character can't
    re-create; `!crear` on a channel is guided to DM; a terminal chapter has no
    room to be born into."""
    node = msg.sender
    if char is not None and char.alive:
        return [_reply_to_sender(msg, vocab.ALREADY_HAS_CHARACTER.format(name=char.name))]
    if msg.kind != "dm":
        # `!crear` on a channel: reply on the channel, never an unsolicited DM.
        return [_reply_to_sender(msg, vocab.USE_BY_DM.format(verb=cmd.keyword))]
    if not world.spawn_room:
        return [Reply("dm", node, vocab.ADVENTURE_OVER)]
    return creation.start_creation(world, node, cmd.arg_text)


def _route_ok(route: str, kind: str) -> bool:
    """Whether a verb with the given route may arrive on this medium."""
    return route == commands.ANY or route == kind


def _wrong_medium(msg: Message, cmd: Command) -> list[Reply]:
    """Privately nudge a player to the right medium for a command."""
    if cmd.route == commands.CHANNEL:       # arrived by DM, belongs on a channel
        return [Reply("dm", msg.sender, vocab.USE_ON_CHANNEL.format(verb=cmd.keyword))]
    # cmd.route == DM: arrived on a channel, belongs in a DM
    return [Reply("dm", msg.sender, vocab.USE_BY_DM.format(verb=cmd.keyword))]


def _handle_help(world: WorldState, msg: Message, cmd: Command,
                 char: Character | None) -> list[Reply]:
    """`ayuda` -> compact command list; `ayuda <comando>` -> that command's detail.
    `ayuda ir` additionally lists where you can currently go — a player must
    always be able to discover their options."""
    if not cmd.args:
        return [_reply_to_sender(msg, render.help_list())]
    keyword = cmd.args[0].lower()
    verb = commands.verb_for(keyword)
    if verb is None or verb not in vocab.COMMAND_HELP:
        return [_reply_to_sender(msg, vocab.HELP_UNKNOWN.format(name=keyword))]
    usage, desc = vocab.COMMAND_HELP[verb]
    medium = vocab.MEDIUM[commands.VERBS[verb].route]
    replies = [_reply_to_sender(msg, f"{usage}: {desc}. {medium}.")]
    if verb == commands.MOVE and char is not None:
        replies.append(_reply_to_sender(msg, render.go_options(world, char)))
    return replies


# --- command handlers --------------------------------------------------

def _handle_status(world: WorldState, node: str, char: Character, cmd: Command,
                   now: float) -> list[Reply]:
    return [Reply("dm", node, render.status_line(world, char))]


def _handle_look(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    return [Reply("dm", node, render.look_text(world, node, char))]


def _handle_inventory(world: WorldState, node: str, char: Character, cmd: Command,
                      now: float) -> list[Reply]:
    if not char.inventory:
        return [Reply("dm", node, vocab.INVENTORY_EMPTY)]
    carried = ", ".join(render.inventory_names(world, char))
    return [Reply("dm", node, vocab.INVENTORY.format(items=carried))]


def _handle_talk(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    return interaction.start_talk(world, node, char, cmd.arg_text,
                                  public=cmd.source == commands.CHANNEL, now=now)


def _handle_quests(world: WorldState, node: str, char: Character, cmd: Command,
                   now: float) -> list[Reply]:
    done = bool(cmd.args) and names.normalize(cmd.args[0]).startswith(
        names.normalize(vocab.DONE_KEYWORD_PREFIX))
    return [Reply("dm", node, quests.quest_log(world, char, done=done))]


def _handle_channels(world: WorldState, node: str, char: Character, cmd: Command,
                     now: float) -> list[Reply]:
    return [Reply("dm", node, secret_channels.held_channels_text(world, node))]


def _handle_buy(world: WorldState, node: str, char: Character, cmd: Command,
                now: float) -> list[Reply]:
    return items.buy(world, node, char, cmd.arg_text)


def _handle_sell(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    return items.sell(world, node, char, cmd.arg_text)


def _handle_abandon(world: WorldState, node: str, char: Character, cmd: Command,
                    now: float) -> list[Reply]:
    return abandon.abandon(world, node, char, cmd.arg_text)


def _handle_use(world: WorldState, node: str, char: Character, cmd: Command,
                now: float) -> list[Reply]:
    return items.use(world, node, char, cmd.arg_text, now)


def _handle_equip(world: WorldState, node: str, char: Character, cmd: Command,
                  now: float) -> list[Reply]:
    return items.equip(world, node, char, cmd.arg_text, now)


def _handle_move(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    return movement.go(world, node, char, cmd.arg_text, now)


def _handle_sneak(world: WorldState, node: str, char: Character, cmd: Command,
                  now: float) -> list[Reply]:
    return movement.sneak(world, node, char, cmd.arg_text, now)


# Every handler takes the clock, because the table is THE routing: the
# clock-aware verbs (attack starts turn deadlines, move can be a flee
# attempt, sneak can end in a pounce) must not need a side channel, and the
# rest simply ignore `now`.
Handler = Callable[[WorldState, str, Character, Command, float], list[Reply]]

_HANDLERS: dict[str, Handler] = {
    commands.ATTACK: combat.player_attack,
    commands.MOVE: _handle_move,
    commands.SNEAK: _handle_sneak,
    commands.STATUS: _handle_status,
    commands.LOOK: _handle_look,
    commands.INVENTORY: _handle_inventory,
    commands.BUY: _handle_buy,
    commands.SELL: _handle_sell,
    commands.TALK: _handle_talk,
    commands.QUESTS: _handle_quests,
    commands.CHANNELS: _handle_channels,
    commands.USE: _handle_use,
    commands.EQUIP: _handle_equip,
    commands.ABANDON: _handle_abandon,
}


# --- transport wiring --------------------------------------------------

def send(transport, replies: list[Reply]) -> None:
    """Emit replies through a transport."""
    for r in replies:
        if r.kind == "dm":
            transport.send_dm(r.target, r.text)
        else:
            transport.broadcast(r.target, r.text)


def pump(world: WorldState, transport, now: float = 0.0) -> None:
    """Process every message currently available from the transport."""
    for msg in transport.receive():
        send(transport, handle_message(world, msg, now))
