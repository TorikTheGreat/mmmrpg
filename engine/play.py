"""Interactive game REPL over the simulated transport.

    python -m engine.play content/campaign.toml

Drive the world as different player nodes; the engine processes each message
and prints the replies it sends back.

    <node> <channel> <text>    speak/act on a channel (J1 plaza hola / J1 plaza !atacar goblin)
    <node> dm <text>           DM the engine            (J1 dm crear Grognak)
    !quit
"""

import sys
import time
from pathlib import Path

from transport.sim import SimTransport, format_incoming, format_outgoing, parse_line

from . import combat, dispatch, raids, story
from .errors import ContentError
from .loader import (
    load_adventures, load_bestiary, load_campaign, load_factions, load_npcs,
    load_origins, load_quests, validate_content,
)
from .state import WorldState

_BANNER = (
    "MMMRPG — game REPL\n"
    "  <node> <channel> <text>   speak/act on a channel (prefix commands with !)\n"
    "  <node> dm <text>          DM the engine\n"
    "  !quit\n"
)


def main(argv: list[str] | None = None) -> int:
    """Load the campaign and hand the world to the REPL — the same loaders and
    engine as the real host, with the radio swapped for a keyboard."""
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print("usage: python -m engine.play <campaign.toml>")
        return 2
    path = Path(argv[0])
    try:
        campaign = load_campaign(path)
        bestiary = load_bestiary(path.parent / "bestiary")
        adventures = load_adventures(path.parent / "adventures", bestiary)
        origins = load_origins(path.parent / "origins")
        npcs = load_npcs(path.parent / "npcs")
        quests = load_quests(path.parent / "quests")
        factions = load_factions(path.parent / "factions")
        validate_content(campaign, adventures, npcs, origins, quests, factions)
    except ContentError as e:
        print(f"content error: {e}")
        return 1
    _repl(WorldState.new(campaign, origins, adventures=adventures, bestiary=bestiary,
                         npcs=npcs, quests=quests, factions=factions),
          SimTransport())
    return 0


def _repl(world: WorldState, transport: SimTransport) -> None:
    """The interactive loop: each input line is one mesh message from whichever
    node you claim to be. Real elapsed time drives the turn machine and raids
    between inputs, so reminders and expiries behave as they would live."""
    print(_BANNER)
    while True:
        try:
            line = input("› ").strip()
        except EOFError:
            print()
            break
        if line in ("!quit", "!q"):
            break

        now = time.monotonic()
        before = len(transport.outbox)
        # Advance the turn machine for the real time elapsed since the last input
        # (in a headless deployment a background loop would call this on a timer).
        dispatch.send(transport, combat.tick(world, now))
        dispatch.send(transport, raids.tick(world, now))
        dispatch.send(transport, dispatch.aftermath(world))   # e.g. a defeat on expiry

        tag, *rest = parse_line(line, dm_node=transport.dm_node)
        if tag == "player":
            print(format_incoming(rest[0]))
            transport.inject(rest[0])
            dispatch.pump(world, transport, now)
        elif tag == "help":
            print(_BANNER)
        elif tag == "error":
            print(f"  ⚠ {rest[0]}")

        for out in transport.outbox[before:]:
            print(format_outgoing(out))


if __name__ == "__main__":
    raise SystemExit(main())
