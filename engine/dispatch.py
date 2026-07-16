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
from dataclasses import dataclass

from transport.base import Message

from . import commands
from . import vocab_es as vocab
from .commands import Command
from .state import Character, WorldState


@dataclass
class Reply:
    """An outbound message the dispatcher wants the transport to send."""
    kind: str      # "channel" | "dm"
    target: str    # channel (location) for "channel", node id for "dm"
    text: str


def handle_message(world: WorldState, msg: Message) -> list[Reply]:
    """Process one incoming message and return the replies to send."""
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

    # Commands allowed before you have a character.
    if cmd.verb == commands.HELP:
        return [_reply_to_sender(msg, vocab.HELP)]
    if cmd.verb == commands.CREATE:
        # Guided creation is implemented in a later step.
        return [Reply("dm", node, vocab.NOT_IMPLEMENTED.format(verb="crear"))]

    if char is None:
        return [Reply("dm", node, vocab.NO_CHARACTER)]

    # Presence as authorization: acting on a channel requires being there.
    if msg.kind == "channel" and char.location != msg.channel:
        return []

    handler = _HANDLERS.get(cmd.verb)
    if handler is None:
        return [Reply("dm", node, vocab.NOT_IMPLEMENTED.format(verb=cmd.keyword))]
    return handler(world, node, char, cmd)


# --- command handlers --------------------------------------------------

def _handle_status(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    return [Reply("dm", node, vocab.STATUS.format(
        name=char.name, hp=char.hp, max_hp=char.max_hp,
        attack=char.attack, hit_chance=char.hit_chance, gold=char.gold))]


def _handle_look(world: WorldState, node: str, char: Character, cmd: Command) -> list[Reply]:
    parts: list[str] = []
    loc = world.campaign.locations.get(char.location)
    if loc:
        parts.append(f"{loc.name}: {loc.description}")
    others = [c.name for c in world.occupants(char.location) if c is not char]
    parts.append(vocab.LOOK_HERE.format(who=", ".join(others)) if others else vocab.LOOK_ALONE)
    return [Reply("dm", node, " | ".join(parts))]


Handler = Callable[[WorldState, str, Character, Command], list[Reply]]

_HANDLERS: dict[str, Handler] = {
    commands.STATUS: _handle_status,
    commands.LOOK: _handle_look,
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
