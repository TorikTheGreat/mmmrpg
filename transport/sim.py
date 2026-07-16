"""Simulated transport + REPL — the Hito 2 test bench.

`SimTransport` implements the contract in memory: outgoing messages pile up
in `outbox`, incoming ones are injected and drained with `receive()`. No game
logic yet; it exists to watch the routing (who, which channel / by DM).

The REPL lets you "speak" as different nodes:

    J1 plaza hola a todos       -> J1 broadcasts on channel `plaza`
    J2 plaza yo voy al dungeon   -> J2 broadcasts on `plaza`
    J1 dm quiero crear personaje -> J1 sends a DM to the engine
    !say plaza the goblin roars  -> the engine (DM) broadcasts on `plaza`
    !dm J1 you have 15 gold      -> the engine sends a DM to J1
    !help / !quit
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterator

from .base import Message, Transport

DM_TARGET = "dm"  # reserved second token in the REPL meaning "send to the engine"


class SimTransport(Transport):
    def __init__(self, dm_node: str = "DM") -> None:
        self.dm_node = dm_node
        self.outbox: list[Message] = []      # captured outgoing (tests / display)
        self._inbox: deque[Message] = deque()

    # --- contract ------------------------------------------------------
    def broadcast(self, location: str, text: str) -> None:
        self.outbox.append(Message(self.dm_node, "channel", location, None, text))

    def send_dm(self, node: str, text: str) -> None:
        self.outbox.append(Message(self.dm_node, "dm", None, node, text))

    def receive(self) -> Iterator[Message]:
        while self._inbox:
            yield self._inbox.popleft()

    # --- simulator helpers --------------------------------------------
    def inject(self, msg: Message) -> None:
        """Simulate an incoming message (a player speaking)."""
        self._inbox.append(msg)


# --- REPL line parsing (pure and testable) -----------------------------

def parse_line(line: str, *, dm_node: str = "DM") -> tuple:
    """Return a tagged tuple:
      ("player", Message) | ("say", channel, text) | ("dm", node, text)
      | ("help", None) | ("quit", None) | ("noop", None) | ("error", msg)
    """
    line = line.strip()
    if not line:
        return ("noop", None)

    if line in ("!help", "!h", "!?"):
        return ("help", None)
    if line in ("!quit", "!q"):
        return ("quit", None)
    if line.startswith("!say"):
        parts = line.split(maxsplit=2)
        if len(parts) < 3:
            return ("error", "usage: !say <channel> <text>")
        return ("say", parts[1], parts[2])
    if line.startswith("!dm"):
        parts = line.split(maxsplit=2)
        if len(parts) < 3:
            return ("error", "usage: !dm <node> <text>")
        return ("dm", parts[1], parts[2])
    if line.startswith("!"):
        return ("error", f"unknown meta-command: {line.split()[0]}")

    # player line: <node> <channel|dm> <text...>
    parts = line.split(maxsplit=2)
    if len(parts) < 3:
        return ("error", "usage: <node> <channel|dm> <text>")
    node, target, text = parts
    if target == DM_TARGET:
        return ("player", Message(node, "dm", None, dm_node, text))
    return ("player", Message(node, "channel", target, None, text))


# --- rendering ---------------------------------------------------------

def format_incoming(m: Message) -> str:
    if m.kind == "dm":
        return f"  ← [DM] {m.sender} → engine: {m.text}"
    return f"  ← [channel:{m.channel}] {m.sender}: {m.text}"


def format_outgoing(m: Message) -> str:
    if m.kind == "dm":
        return f"  → [DM] {m.sender} → {m.to}: {m.text}"
    return f"  → [channel:{m.channel}] {m.sender}: {m.text}"


# --- REPL --------------------------------------------------------------

_BANNER = (
    "MMMRPG — simulated transport (Hito 2, no game logic)\n"
    "  <node> <channel> <text>   broadcast on a channel   (e.g. J1 plaza hola)\n"
    "  <node> dm <text>          DM to the engine         (e.g. J1 dm crear)\n"
    "  !say <channel> <text>     the engine broadcasts\n"
    "  !dm <node> <text>         the engine sends a DM\n"
    "  !help  !quit\n"
)


def run_repl(transport: SimTransport | None = None) -> None:
    t = transport or SimTransport()
    print(_BANNER)
    while True:
        try:
            line = input("› ")
        except EOFError:
            print()
            break
        res = parse_line(line, dm_node=t.dm_node)
        tag = res[0]
        if tag == "noop":
            continue
        if tag == "quit":
            break
        if tag == "help":
            print(_BANNER)
        elif tag == "error":
            print(f"  ⚠ {res[1]}")
        elif tag == "player":
            t.inject(res[1])
            for got in t.receive():
                print(format_incoming(got))
        elif tag == "say":
            t.broadcast(res[1], res[2])
            print(format_outgoing(t.outbox[-1]))
        elif tag == "dm":
            t.send_dm(res[1], res[2])
            print(format_outgoing(t.outbox[-1]))
