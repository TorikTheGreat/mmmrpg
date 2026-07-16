"""Interactive game REPL over the simulated transport.

    python -m engine.play content/poc_adventure.toml

Drive the world as different player nodes; the engine processes each message
and prints the replies it sends back.

    <node> <channel> <text>    speak/act on a channel   (J1 plaza hola  /  J1 plaza !atacar goblin)
    <node> dm <text>           DM the engine            (J1 dm estado)
    !spawn <node> <name> <loc> debug: place a character (until guided creation exists)
    !quit

`!spawn` is a temporary scaffold so the loop can be exercised before the
guided character-creation flow is built.
"""

import sys
from pathlib import Path

from transport.sim import SimTransport, format_incoming, format_outgoing, parse_line

from . import dispatch
from .errors import ContentError
from .loader import load_campaign, load_origins
from .state import WorldState, new_character

_BANNER = (
    "MMMRPG — game REPL\n"
    "  <node> <channel> <text>     speak/act on a channel (prefix commands with !)\n"
    "  <node> dm <text>            DM the engine\n"
    "  !spawn <node> <name> <loc>  debug: place a character\n"
    "  !quit\n"
)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m engine.play <campaign.toml>")
        return 2
    path = Path(argv[0])
    try:
        campaign = load_campaign(path)
        origins = load_origins(path.parent / "origins")
    except ContentError as e:
        print(f"content error: {e}")
        return 1
    _repl(WorldState.new(campaign, origins), SimTransport())
    return 0


def _repl(world: WorldState, transport: SimTransport) -> None:
    print(_BANNER)
    seed = 0
    while True:
        try:
            line = input("› ").strip()
        except EOFError:
            print()
            break

        if line in ("!quit", "!q"):
            break
        if line.startswith("!spawn"):
            seed += 1
            _spawn(world, line, seed)
            continue

        tag, *rest = parse_line(line, dm_node=transport.dm_node)
        if tag == "player":
            msg = rest[0]
            print(format_incoming(msg))
            first_reply = len(transport.outbox)
            transport.inject(msg)
            dispatch.pump(world, transport)
            for out in transport.outbox[first_reply:]:
                print(format_outgoing(out))
        elif tag == "help":
            print(_BANNER)
        elif tag == "error":
            print(f"  ⚠ {rest[0]}")
        # "say"/"dm"/"noop"/"quit" from the sim grammar are not used here


def _spawn(world: WorldState, line: str, seed: int) -> None:
    parts = line.split()
    if len(parts) != 4:
        print("  usage: !spawn <node> <name> <location>")
        return
    _, node, name, location = parts
    if location not in world.campaign.locations:
        print(f"  unknown location: {location}")
        return
    char = new_character(name, world.campaign.character_start, seed=seed)
    char.location = location
    world.characters[node] = char
    print(f"  spawned {name} ({node}) at {location}")


if __name__ == "__main__":
    raise SystemExit(main())
