"""Interactive game REPL over the simulated transport.

    python -m engine.play content/poc_adventure.toml

Drive the world as different player nodes; the engine processes each message
and prints the replies it sends back.

    <node> <channel> <text>    speak/act on a channel (J1 plaza hola / J1 plaza !atacar goblin)
    <node> dm <text>           DM the engine            (J1 dm crear Grognak)
    !quit
"""

import sys
from pathlib import Path

from transport.sim import SimTransport, format_incoming, format_outgoing, parse_line

from . import dispatch
from .errors import ContentError
from .loader import load_campaign, load_origins
from .state import WorldState

_BANNER = (
    "MMMRPG — game REPL\n"
    "  <node> <channel> <text>   speak/act on a channel (prefix commands with !)\n"
    "  <node> dm <text>          DM the engine\n"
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
    while True:
        try:
            line = input("› ").strip()
        except EOFError:
            print()
            break
        if line in ("!quit", "!q"):
            break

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


if __name__ == "__main__":
    raise SystemExit(main())
