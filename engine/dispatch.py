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

from transport.base import Message

from . import (abandon, combat, commands, creation, interaction, items, names, quests, raids, render,
               secret_channels, stealth, story)
from . import vocab_es as vocab
from .commands import Command
from .reply import Reply
from .state import Character, PendingCreation, WorldState


def handle_message(world: WorldState, msg: Message, now: float = 0.0) -> list[Reply]:
    """Process one incoming message and return the replies to send."""
    # Blocked nodes are ignored outright — no reply, no state change. Silence
    # is deliberate: an answer would hand a spammer an amplifier (every probe
    # costs us airtime) and confirm the block is working. The list itself is
    # host config (see WorldState.blocked); the gate lives here so the game
    # state is protected no matter which transport delivered the message.
    if msg.sender in world.blocked:
        return []

    # `!!` re-runs the last command this player sent the same way (channel or
    # DM). Replayed as if typed now, so every gate (turn, presence, medium)
    # judges it fresh — on a channel, in whatever room the player is in NOW.
    if (msg.text or "").strip() == commands.REPEAT_LAST:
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

    # `!<number>` on a channel: an answer to that room's public scene, or to
    # one's own decision there (only the player standing in the room counts).
    if msg.kind == "channel":
        bare = (msg.text or "").strip()
        if bare.startswith(commands.DEFAULT_PREFIX) and bare[1:].strip().isdecimal():
            char = world.characters.get(msg.sender)
            if char is not None and char.alive and char.location == msg.channel:
                answered = interaction.answer_in_room(
                    world, msg.sender, char, msg.channel, bare[1:].strip(), now)
                if answered is not None:
                    return answered + aftermath(world)

    # `repetir` resends the last DM burst verbatim — before any flow claims
    # the text, so it works mid-dialogue and before the character exists
    # (creation's free-text description stage excepted: there it is prose).
    tag, cmd = commands.parse_command(msg.text, source=msg.kind)
    if tag == "command" and cmd.verb == commands.REPEAT:
        pending = world.pending.get(msg.sender)
        if not (isinstance(pending, PendingCreation) and pending.stage == "describe"):
            return _resend(world, msg)

    # A DM from a player mid-flow (creation, an NPC talk, a prologue) is an
    # answer to that flow, not a command — with one escape hatch: during a
    # *dialogue* the only valid answers are numbers, so a recognizable command
    # ("ir plaza", "estado") is unambiguous — it ends the conversation and runs
    # normally, instead of trapping the player in "pick a number". Only a
    # command that will actually run counts: a channel-only verb typed by DM
    # ("atacar goblin") would just be refused, and destroying the player's
    # place in the flow for a command that never executes helps no one.
    # Creation keeps every DM (its describe stage takes free text).
    if msg.kind == "dm" and msg.sender in world.pending:
        pending = world.pending[msg.sender]
        if not isinstance(pending, PendingCreation):
            if tag == "command" and cmd.verb in commands.READ_ONLY:
                # Looking at your own sheet is not walking away: answer, then
                # put the question back in front of the player.
                world.last_command[(msg.sender, msg.kind)] = msg.text
                return (_dispatch(world, msg, cmd, now)
                        + interaction.reminder(world, msg.sender))
            char = world.characters.get(msg.sender)
            if (tag == "command" and cmd.verb == commands.TALK and char is not None
                    and interaction.already_talking_to(world, msg.sender, char, cmd.arg_text)):
                # «hablar Mira» while talking to Mira: you are already here —
                # the open question again, not a walk-out-and-back-in
                # (playtest 2026-09-25: it restarted her greeting).
                return interaction.reminder(world, msg.sender)
            if tag == "command" and cmd.route != commands.CHANNEL:
                interaction.close(world, msg.sender)
                return ([Reply("dm", msg.sender, vocab.DIALOGUE_LEFT)]
                        + handle_message(world, msg, now))
        if isinstance(pending, PendingCreation):
            replies = creation.advance_creation(world, msg.sender, msg.text)
        else:
            replies = interaction.advance_dialogue(world, msg.sender, msg.text, now=now)
        return replies + aftermath(world)

    if tag in ("chat", "empty", "noop"):
        return []                              # not a command — ignore
    if tag == "error":
        if (msg.text or "").strip().lstrip(commands.DEFAULT_PREFIX).strip().isdecimal():
            # A bare number answers a question — but none is open for them.
            # Said privately: nothing for the room to hear.
            return [Reply("dm", msg.sender, vocab.NO_OPEN_QUESTION)]
        return [_reply_to_sender(msg, cmd)]
    world.last_command[(msg.sender, msg.kind)] = msg.text
    replies = _dispatch(world, msg, cmd, now)
    return replies + aftermath(world)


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


def _handle_create(world: WorldState, msg: Message, cmd: Command, char) -> list[Reply]:
    """`crear`: get a character, or replace a dead one. A live character can't
    re-create; `!crear` on a channel is guided to DM; a terminal chapter has no
    room to be born into."""
    node = msg.sender
    if char is not None and char.alive:
        return [_reply_to_sender(msg, vocab.ALREADY_HAS_CHARACTER.format(name=char.name))]
    if msg.kind != "dm":
        # `!crear` on a channel: reply on the channel, never an unsolicited DM.
        return [_reply_to_sender(msg, vocab.USE_BY_DM.format(verb=cmd.keyword))]
    if not world.spawn:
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


def _handle_help(world: WorldState, msg: Message, cmd: Command, char) -> list[Reply]:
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
    names = ", ".join(render.inventory_names(world, char))
    return [Reply("dm", node, vocab.INVENTORY.format(items=names))]


def _handle_talk(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    return interaction.start_talk(world, node, char, cmd.arg_text,
                                  public=cmd.source == commands.CHANNEL, now=now)


def _handle_quests(world: WorldState, node: str, char: Character, cmd: Command,
                   now: float) -> list[Reply]:
    done = bool(cmd.args) and names.normalize(cmd.args[0]).startswith(
        names.normalize(vocab.DONE_KEYWORD)[:6])
    return [Reply("dm", node, quests.status_lines(world, char, done=done))]


def _handle_channels(world: WorldState, node: str, char: Character, cmd: Command,
                     now: float) -> list[Reply]:
    return [Reply("dm", node, secret_channels.held_lines(world, node))]


def _handle_buy(world: WorldState, node: str, char: Character, cmd: Command,
                now: float) -> list[Reply]:
    shop = world.campaign.shop
    if shop is None or char.location != shop.location:
        return [Reply("dm", node, vocab.BUY_NO_SHOP_HERE)]
    item_id = names.find(cmd.arg_text, [(it.id, it.name) for it in shop.items])
    item = shop.by_id().get(item_id) if item_id else None
    if item is None:
        return [Reply("dm", node, vocab.BUY_NO_ITEM.format(item=cmd.arg_text))]
    if item.stock is not None and world.shop_stock.get(item.id, 0) <= 0:
        return [Reply("dm", node, vocab.BUY_NO_STOCK.format(item=item.name))]
    if char.gold < item.price:
        return [Reply("dm", node, vocab.BUY_NO_GOLD.format(
            item=item.name, price=item.price, gold=char.gold))]

    char.gold -= item.price
    char.inventory.append(item.id)
    if item.stock is not None:
        world.shop_stock[item.id] -= 1
    bought = vocab.BUY_OK.format(item=item.name, price=item.price, gold=char.gold)
    if item.slot:           # equipment does nothing until worn: say how
        # The id, as the shop lists it «(espada_corta)»: one word to type
        # (playtest 2026-09-25 — the name works too, but the hint should show
        # the same form the player just used to buy).
        bought += " " + vocab.BUY_EQUIP_HINT.format(id=item.id)
    return [Reply("dm", node, bought)]


def _handle_abandon(world: WorldState, node: str, char: Character, cmd: Command,
                    now: float) -> list[Reply]:
    return abandon.abandon(world, node, char, cmd.arg_text)


def _handle_use(world: WorldState, node: str, char: Character, cmd: Command,
                now: float) -> list[Reply]:
    return items.use(world, node, char, cmd.arg_text, now)


def _handle_equip(world: WorldState, node: str, char: Character, cmd: Command,
                  now: float) -> list[Reply]:
    return items.equip(world, node, char, cmd.arg_text, now)


def _move_gate(world: WorldState, node: str, char: Character, cmd: Command):
    """The checks `ir` and `colarse` share; returns (dest, refusal-replies).

    `atrapado.*` is the content's shackle namespace: any such flag on the
    character blocks ALL movement until the content clears it (a cell, a
    hunter's net, a paralysis — the engine doesn't know which; the flag is
    the cage and `clear_flags` is the key)."""
    if stealth.is_trapped(char):
        return None, [Reply("dm", node, vocab.CANT_MOVE_TRAPPED)]
    active = world.locations_for(char)
    dest = names.find(cmd.arg_text, [(loc, render.loc_name(world, loc)) for loc in active])
    if dest is None:
        return None, [Reply("dm", node,
                            vocab.CANT_GO.format(place=cmd.arg_text, options=", ".join(active)))]
    if dest == char.location:
        return None, [Reply("dm", node,
                            vocab.ALREADY_HERE.format(place=render.loc_name(world, dest)))]
    return dest, []


def _handle_move(world: WorldState, node: str, char: Character, cmd: Command,
                 now: float) -> list[Reply]:
    dest, refusal = _move_gate(world, node, char, cmd)
    if dest is None:
        return refusal
    replies: list[Reply] = []
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        # Moving out of a fight is an escape attempt: your turn, one roll,
        # and the try costs the turn either way (see combat.attempt_flee).
        fled, flee_replies = combat.attempt_flee(world, node, char, now)
        replies += flee_replies
        if not fled:
            return replies
    origin = char.location
    replies += stealth.reveal(world, node, char)   # walking openly ends hiding
    char.location = dest
    if origin:                              # departure and arrival are public (channel)
        replies.append(Reply("channel", origin, vocab.LEAVES.format(name=char.name)))
    replies.append(Reply("channel", dest, vocab.ARRIVES.format(name=char.name)))
    replies += interaction.cancel_if_left(world, node, char)   # you can't talk from another room
    # Walking into a room where a fight is under way puts you *in* the fight.
    replies += combat.join_if_fighting(world, node, char)
    replies.append(Reply("dm", node, render.look_text(world, node, char)))   # new context, privately
    return replies


def _sneak_combat_gate(world: WorldState, node: str, char: Character) -> list[Reply]:
    """You cannot slip out of a melee unseen: `colarse` stays refused in a
    fight — escaping is `ir`'s open, priced attempt."""
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        return [Reply("dm", node, vocab.CANT_MOVE_IN_COMBAT)]
    return []


def _handle_sneak(world: WorldState, node: str, char: Character, cmd: Command,
                  now: float) -> list[Reply]:
    """`colarse`: move without announcing the arrival. The DEPARTURE is still
    public (the design suppresses the arrival — the room you leave saw you
    go, it just doesn't know where to); who learns of the arrival is decided
    by perception rolls, one DM each (the airtime price of secrecy)."""
    refused = _sneak_combat_gate(world, node, char)
    if refused:
        return refused
    dest, refusal = _move_gate(world, node, char, cmd)
    if dest is None:
        return refusal
    origin = char.location
    replies: list[Reply] = []
    if origin and not char.sneaking:
        replies.append(Reply("channel", origin, vocab.LEAVES.format(name=char.name)))
    char.location = dest
    replies += interaction.cancel_if_left(world, node, char)
    sneak_replies, pouncer = stealth.sneak_in(world, node, char)
    replies += sneak_replies
    if pouncer is not None:                 # caught by an "attack" creature
        replies += combat.pounce(world, node, char, pouncer, now)
    elif char.sneaking:    # unnoticed (or quiet watchers only): stays out of any fight
        replies.append(Reply("dm", node, vocab.SNEAK_OK.format(
            location=render.loc_ref(world, dest))))
    else:                  # somebody shouted: the entrance was public after all
        replies += combat.join_if_fighting(world, node, char)
    if char.alive:         # the pounce may have been the last thing they saw
        replies.append(Reply("dm", node, render.look_text(world, node, char)))
    return replies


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
