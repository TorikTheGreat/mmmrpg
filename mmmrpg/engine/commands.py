"""Command grammar and parser.

Pure and testable: text (+ how it arrived) -> a structured `Command`, or a
non-command result. No game state is touched here.

Routing / prefix rule:
  - A DM to the engine *is* a command: the whole text is parsed (a leading
    `!` is tolerated and stripped).
  - A channel message is a command only if it starts with the `!` prefix;
    otherwise it's human chatter the engine ignores.

Canonical verb ids are English; the keywords players type are localized in
the vocabulary in force (`engine.vocab`). When a guided flow is in progress
(e.g. character creation), the dispatcher routes the player's text to that
flow instead of calling this parser.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

from . import names, vocab

# Canonical verb ids. These strings are what vocab KEYWORDS map to and what
# COMMAND_HELP is keyed by: the ids are fixed, only the Python names may change.
CREATE = "create"
LOOK = "look"
STATUS = "status"
INVENTORY = "inventory"
MOVE = "move"
SNEAK = "sneak"
BUY = "buy"
SELL = "sell"
ATTACK = "attack"
TALK = "talk"
QUESTS = "quests"
CHANNELS = "channels"
HELP = "help"
RESEND = "repeat"          # `repetir`: the last DM burst sent again, verbatim
USE = "use"
EQUIP = "equip"
ABANDON = "abandon"

# Expected route of a command (enforced later by the dispatcher).
CHANNEL = "channel"
DM = "dm"
ANY = "any"

# What makes a channel message a command (and is tolerated at the start of a DM).
PREFIX = "!"

# Typed alone, re-runs the player's last command sent the same way (channel
# or DM) — fighting today is `!atacar x` over and over, and the T-Deck's
# keyboard makes every character count.
RERUN_LAST = "!!"

# Tags of what `parse_command` found.
COMMAND = "command"
CHAT = "chat"
EMPTY = "empty"
ERROR = "error"


@dataclass(frozen=True)
class VerbSpec:
    """How a verb behaves: its expected route (channel / DM / any) and how
    many positional arguments it requires."""
    route: str
    min_args: int = 0


VERBS: dict[str, VerbSpec] = {
    CREATE:    VerbSpec(DM, min_args=1),
    LOOK:      VerbSpec(DM),
    STATUS:    VerbSpec(DM),
    INVENTORY: VerbSpec(DM),
    MOVE:      VerbSpec(ANY, min_args=1),
    # Sneaking announced on a channel would be a contradiction in terms.
    SNEAK:     VerbSpec(DM, min_args=1),
    BUY:       VerbSpec(DM, min_args=1),
    SELL:      VerbSpec(DM, min_args=1),
    ATTACK:    VerbSpec(CHANNEL, min_args=1),
    # By DM, talking is private: what an NPC tells you is YOURS to share,
    # hold back or lie about — the asymmetric information the diplomacy layer
    # runs on. `!hablar` on an ADVENTURE channel opens a public scene the
    # group shares (Marco, playtest 2026-09-24); on a world channel it is
    # refused — the world is where secrets live.
    TALK:      VerbSpec(ANY, min_args=1),
    QUESTS:    VerbSpec(DM),
    # Keys by DM only, obviously: answering `canales` on a shared channel
    # would broadcast every secret the asker holds.
    CHANNELS:  VerbSpec(DM),
    HELP:      VerbSpec(ANY),
    # By DM, where the lost message was going.
    RESEND:    VerbSpec(DM),
    # Any medium: in a fight it's your turn's action (said on the channel,
    # like `atacar`); outside one, a private DM.
    USE:       VerbSpec(ANY, min_args=1),
    EQUIP:     VerbSpec(ANY, min_args=1),
    ABANDON:   VerbSpec(DM),
}

# Verbs that only READ the player's own state: they may run in the middle of
# a conversation without ending it (Marco, playtest 2026-09-24: before
# accepting a quest you must be able to check if you're ready, if you carry
# what the NPC wants, or what else you have on).
READ_ONLY = frozenset({STATUS, INVENTORY, QUESTS, HELP, CHANNELS})


@dataclass
class Command:
    """A parsed player command, ready for the dispatcher."""
    verb: str                                # canonical id (English)
    args: list[str] = field(default_factory=list)   # whitespace-split arguments
    arg_text: str = ""                       # raw remainder (for free text, e.g. a name)
    route: str = ANY                         # expected route of this verb
    keyword: str = ""                        # the keyword the player actually typed (localized)
    source: str = DM                         # how it arrived: "channel" or "dm"


class Parsed(NamedTuple):
    """What `parse_command` made of a text: a tag, and what goes with it —
    the `Command` (COMMAND), the message to show (ERROR), or None."""
    tag: str
    payload: Command | str | None


def verb_for(keyword: str) -> str | None:
    """The verb a typed keyword means, or None. Compared the way names are
    (case and accents don't matter): a phone keyboard happily writes
    «misión» or «Ayuda»."""
    wanted = names.normalize(keyword)
    return next((verb for typed, verb in vocab.KEYWORDS.items()
                 if names.normalize(typed) == wanted), None)


def bare_number(text: str) -> str | None:
    """The number in a text that is only a number, prefixed or not («2»,
    «!2», «! 2») — how a player answers an open question — else None."""
    stripped = (text or "").strip().lstrip(PREFIX).strip()
    return stripped if stripped.isdecimal() else None


def parse_command(text: str, *, source: str) -> Parsed:
    """Parse an incoming message into a command.

    `source` is the message kind: "channel" or "dm" (matches Message.kind).
    Returns (tag, payload):
      (COMMAND, Command) | (CHAT, None) | (EMPTY, None) | (ERROR, message)
    """
    text = (text or "").strip()
    if not text:
        return Parsed(EMPTY, None)

    if source == CHANNEL:
        if not text.startswith(PREFIX):
            return Parsed(CHAT, None)           # human chatter — engine ignores
        text = text[len(PREFIX):].strip()
    elif text.startswith(PREFIX):
        # dm: the whole message is a command; tolerate a leading prefix
        text = text[len(PREFIX):].strip()

    if not text:                                # bare prefix, on channel or DM
        return Parsed(ERROR, vocab.EMPTY_AFTER_PREFIX)

    parts = text.split()
    keyword = parts[0].lower()
    verb = verb_for(keyword)
    if verb is None:
        return Parsed(ERROR, vocab.UNKNOWN.format(kw=keyword))

    spec = VERBS[verb]
    args = parts[1:]
    arg_text = text[len(parts[0]):].strip()
    if len(args) < spec.min_args:
        return Parsed(ERROR, vocab.USAGE.get(verb, f"usage: {verb}"))

    return Parsed(COMMAND, Command(verb=verb, args=args, arg_text=arg_text,
                                   route=spec.route, keyword=keyword, source=source))
