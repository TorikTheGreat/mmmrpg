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

from . import commands, creation, render
from . import vocab_es as vocab
from .commands import Command
from .reply import Reply
from .state import Character, WorldState


def handle_message(world: WorldState, msg: Message) -> list[Reply]:
    """Process one incoming message and return the replies to send."""
    # A DM from a player mid-creation is an answer to the guided flow,
    # not a command.
    if msg.kind == "dm" and msg.sender in world.pending:
        return creation.advance_creation(world, msg.sender, msg.text)

    tag, payload = commands.parse_command(msg.text, source=msg.kind)
    if tag in ("chat", "empty", "noop"):
        return []                              # not a command — ignore
    if tag == "error":
        return [_reply_to_sender(msg, payload)]
    return _dispatch(world, msg, payload)


def _reply_to_sender(msg: Message, text: str) -> Reply:
    """Answer on the same medium the message arrived by."""
    if msg.kind == "dm":
        return Reply("dm", msg.sender, text)
    return Reply("channel", msg.channel, text)


def _dispatch(world: WorldState, msg: Message, cmd: Command) -> list[Reply]:
    node = msg.sender
    char = world.characters.get(node)

    # Help is always available, on any medium.
    if cmd.verb == commands.HELP:
        return _handle_help(msg, cmd)

    # Onboarding takes priority over route enforcement: someone without a
    # character is either creating one or being pointed at `crear`.
    if char is None:
        if cmd.verb == commands.CREATE:
            if msg.kind == "dm":
                return creation.start_creation(world, node, cmd.arg_text)
            # `!crear` on a channel: nudge them to do it privately.
            return [Reply("dm", node, vocab.USE_BY_DM.format(verb=cmd.keyword))]
        # Any other verb without a character: prompt on DM, ignore on a channel
        # (so a bystander never gets an unsolicited DM).
        return [Reply("dm", node, vocab.NO_CHARACTER)] if msg.kind == "dm" else []

    # From here the sender has a character.
    if cmd.verb == commands.CREATE:
        return [_reply_to_sender(msg, vocab.ALREADY_HAS_CHARACTER.format(name=char.name))]

    # A verb must arrive on its expected medium (channel vs DM).
    if not _route_ok(cmd.route, msg.kind):
        return _wrong_medium(msg, cmd)

    # Presence as authorization: acting on a channel requires being there.
    if msg.kind == "channel" and char.location != msg.channel:
        return []

    handler = _HANDLERS.get(cmd.verb)
    if handler is None:
        return [_reply_to_sender(msg, vocab.NOT_IMPLEMENTED.format(verb=cmd.keyword))]
    return handler(world, node, char, cmd)


def _route_ok(route: str, kind: str) -> bool:
    """Whether a verb with the given route may arrive on this medium."""
    return route == commands.ANY or route == kind


def _wrong_medium(msg: Message, cmd: Command) -> list[Reply]:
    """Privately nudge a player to the right medium for a command."""
    if cmd.route == commands.CHANNEL:       # arrived by DM, belongs on a channel
        return [Reply("dm", msg.sender, vocab.USE_ON_CHANNEL.format(verb=cmd.keyword))]
    # cmd.route == DM: arrived on a channel, belongs in a DM
    return [Reply("dm", msg.sender, vocab.USE_BY_DM.format(verb=cmd.keyword))]


def _handle_help(msg: Message, cmd: Command) -> list[Reply]:
    """`ayuda` -> compact command list; `ayuda <comando>` -> that command's detail."""
    if not cmd.args:
        return [_reply_to_sender(msg, render.help_list())]
    keyword = cmd.args[0].lower()
    verb = vocab.KEYWORDS.get(keyword)
    if verb is None or verb not in vocab.COMMAND_HELP:
        return [_reply_to_sender(msg, vocab.HELP_UNKNOWN.format(name=keyword))]
    usage, desc = vocab.COMMAND_HELP[verb]
    medium = vocab.MEDIUM[commands.VERBS[verb].route]
    return [_reply_to_sender(msg, f"{usage} — {desc}. {medium}.")]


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


def _handle_attack(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    loc = char.location   # attack is channel-route + presence-checked: loc == the channel
    monster = world.monsters.get(cmd.args[0])
    if monster is None or not monster.alive or monster.location != loc:
        return [Reply("channel", loc, vocab.ATTACK_NO_TARGET.format(target=cmd.args[0]))]

    if world.combat_roll(100) > char.hit_chance:
        return [Reply("channel", loc, vocab.ATTACK_MISS.format(attacker=char.name, target=monster.name))]

    monster.hp = max(0, monster.hp - char.attack)
    replies = [Reply("channel", loc, vocab.ATTACK_HIT.format(
        attacker=char.name, target=monster.name, damage=char.attack))]
    if not monster.alive:
        replies.append(Reply("channel", loc, vocab.MONSTER_DOWN.format(target=monster.name)))
        if monster.loot_gold:
            char.gold += monster.loot_gold
            replies.append(Reply("channel", loc, vocab.LOOT.format(
                attacker=char.name, loot=monster.loot_gold)))
    return replies


def _handle_move(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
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
    commands.ATTACK: _handle_attack,
}


# --- transport wiring --------------------------------------------------

def send(transport, replies: list[Reply]) -> None:
    """Emit replies through a transport."""
    for r in replies:
        if r.kind == "dm":
            transport.send_dm(r.target, r.text)
        else:
            transport.broadcast(r.target, r.text)


def pump(world: WorldState, transport) -> None:
    """Process every message currently available from the transport."""
    for msg in transport.receive():
        send(transport, handle_message(world, msg))
