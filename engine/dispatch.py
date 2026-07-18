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

from transport.base import Message

from . import combat, commands, creation, render, story
from . import vocab_es as vocab
from .commands import Command
from .reply import Reply
from .state import Character, WorldState


def handle_message(world: WorldState, msg: Message, now: float = 0.0) -> list[Reply]:
    """Process one incoming message and return the replies to send."""
    # A DM from a player mid-creation is an answer to the guided flow,
    # not a command.
    if msg.kind == "dm" and msg.sender in world.pending:
        return creation.advance_creation(world, msg.sender, msg.text) + story.advance_story(world)

    tag, payload = commands.parse_command(msg.text, source=msg.kind)
    if tag in ("chat", "empty", "noop"):
        return []                              # not a command — ignore
    if tag == "error":
        return [_reply_to_sender(msg, payload)]
    replies = _dispatch(world, msg, payload, now)
    char = world.characters.get(msg.sender)
    at_after_cmd = char.location if char else None
    story_replies = story.advance_story(world)     # the command may trigger a chapter jump
    if char is not None and payload.verb == commands.MOVE and char.location != at_after_cmd:
        # Stepping onto a threshold (e.g. the crypt's mouth) instantly descends the
        # party into the next chapter, relocating them. The move's own "you arrive"
        # replies are for a place they no longer occupy — drop the stale threshold
        # arrival (its channel) and personal look (DM); the new chapter sends its scene.
        replies = [r for r in replies
                   if r.target != at_after_cmd
                   and not (r.kind == "dm" and r.target == msg.sender)]
    return replies + story_replies


def _reply_to_sender(msg: Message, text: str) -> Reply:
    """Answer on the same medium the message arrived by."""
    if msg.kind == "dm":
        return Reply("dm", msg.sender, text)
    return Reply("channel", msg.channel, text)


def _dispatch(world: WorldState, msg: Message, cmd: Command, now: float) -> list[Reply]:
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

    if cmd.verb == commands.ATTACK:
        return combat.player_attack(world, node, char, cmd, now)

    handler = _HANDLERS.get(cmd.verb)
    if handler is None:
        return [_reply_to_sender(msg, vocab.NOT_IMPLEMENTED.format(verb=cmd.keyword))]
    return handler(world, node, char, cmd)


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
    if not world.active_locations():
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
    verb = vocab.KEYWORDS.get(keyword)
    if verb is None or verb not in vocab.COMMAND_HELP:
        return [_reply_to_sender(msg, vocab.HELP_UNKNOWN.format(name=keyword))]
    usage, desc = vocab.COMMAND_HELP[verb]
    medium = vocab.MEDIUM[commands.VERBS[verb].route]
    replies = [_reply_to_sender(msg, f"{usage} — {desc}. {medium}.")]
    if verb == commands.MOVE and char is not None:
        replies.append(_reply_to_sender(msg, render.go_options(world, char)))
    return replies


# --- command handlers --------------------------------------------------

def _handle_status(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    return [Reply("dm", node, render.status_line(char))]


def _handle_look(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    return [Reply("dm", node, render.look_text(world, char))]


def _handle_inventory(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    if not char.inventory:
        return [Reply("dm", node, vocab.INVENTORY_EMPTY)]
    names = ", ".join(render.item_names(world, char.inventory))
    return [Reply("dm", node, vocab.INVENTORY.format(items=names))]


def _handle_buy(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    shop = world.campaign.shop
    if shop is None or char.location != shop.location:
        return [Reply("dm", node, vocab.BUY_NO_SHOP_HERE)]
    item = shop.by_id().get(cmd.args[0])
    if item is None:
        return [Reply("dm", node, vocab.BUY_NO_ITEM.format(item=cmd.args[0]))]
    if item.stock is not None and world.shop_stock.get(item.id, 0) <= 0:
        return [Reply("dm", node, vocab.BUY_NO_STOCK.format(item=item.name))]
    if char.gold < item.price:
        return [Reply("dm", node, vocab.BUY_NO_GOLD.format(
            item=item.name, price=item.price, gold=char.gold))]

    char.gold -= item.price
    char.inventory.append(item.id)
    if item.stock is not None:
        world.shop_stock[item.id] -= 1
    return [Reply("dm", node, vocab.BUY_OK.format(item=item.name, price=item.price, gold=char.gold))]


def _handle_move(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    fight = world.combats.get(char.location)
    if fight is not None and node in fight.order:
        return [Reply("dm", node, vocab.CANT_MOVE_IN_COMBAT)]
    dest = cmd.args[0] if cmd.args else ""
    active = world.active_locations()
    if dest not in active:
        return [Reply("dm", node, vocab.CANT_GO.format(place=dest, options=", ".join(active)))]
    if dest == char.location:
        return [Reply("dm", node, vocab.ALREADY_HERE.format(place=render.loc_name(world, dest)))]

    origin = char.location
    char.location = dest
    replies: list[Reply] = []
    if origin:                              # departure and arrival are public (channel)
        replies.append(Reply("channel", origin, vocab.LEAVES.format(name=char.name)))
    replies.append(Reply("channel", dest, vocab.ARRIVES.format(name=char.name)))
    replies.append(Reply("dm", node, render.look_text(world, char)))   # new context, privately
    return replies


Handler = Callable[[WorldState, str, Character, Command], list[Reply]]

_HANDLERS: dict[str, Handler] = {
    commands.STATUS: _handle_status,
    commands.LOOK: _handle_look,
    commands.INVENTORY: _handle_inventory,
    commands.MOVE: _handle_move,
    commands.BUY: _handle_buy,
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
