"""Command grammar and parser.

Pure and testable: text (+ how it arrived) -> a structured `Command`, or a
non-command result. No game state is touched here.

Routing / prefix rule:
  - A DM to the engine *is* a command: the whole text is parsed (a leading
    `!` is tolerated and stripped).
  - A channel message is a command only if it starts with the `!` prefix;
    otherwise it's human chatter the engine ignores.

Canonical verb ids are English; the keywords players type are localized in
the vocabulary in force (`engine.vocab`). When a guided flow is in progress (e.g. character
creation), the dispatcher routes the player's text to that flow instead of
calling this parser.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import names
from . import vocab

# Canonical verb ids.
CREATE = "create"
LOOK = "look"
STATUS = "status"
INVENTORY = "inventory"
MOVE = "move"
SNEAK = "sneak"
BUY = "buy"
ATTACK = "attack"
TALK = "talk"
QUESTS = "quests"
CHANNELS = "channels"
HELP = "help"
REPEAT = "repeat"
USE = "use"
EQUIP = "equip"
ABANDON = "abandon"

# Expected route of a command (enforced later by the dispatcher).
CHANNEL = "channel"
DM = "dm"
ANY = "any"

DEFAULT_PREFIX = "!"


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
    SNEAK:     VerbSpec(DM, min_args=1),
    #  Sneaking announced on a channel would be a contradiction in terms.
    BUY:       VerbSpec(DM, min_args=1),
    ATTACK:    VerbSpec(CHANNEL, min_args=1),
    TALK:      VerbSpec(ANY, min_args=1),
    #  By DM, talking is private: what an NPC tells you is YOURS to share,
    #  hold back or lie about — the asymmetric information the diplomacy layer
    #  runs on. `!hablar` on an ADVENTURE channel opens a public scene the
    #  group shares (Marco, playtest 2026-09-24); on a world channel it is
    #  refused — the world is where secrets live.
    QUESTS:    VerbSpec(DM),
    CHANNELS:  VerbSpec(DM),
    #  Keys by DM only, obviously: answering `canales` on a shared channel
    #  would broadcast every secret the asker holds.
    HELP:      VerbSpec(ANY),
    REPEAT:    VerbSpec(DM),
    #  Resends the last DM burst — by DM, where the lost message was going.
    USE:       VerbSpec(ANY, min_args=1),
    EQUIP:     VerbSpec(ANY, min_args=1),
    #  Any medium: in a fight it's your turn's action (said on the channel,
    #  like `atacar`); outside one, a private DM.
    ABANDON:   VerbSpec(DM),
}

# Verbs that only READ the player's own state: they may run in the middle of
# a conversation without ending it (Marco, playtest 2026-09-24: before
# accepting a quest you must be able to check if you're ready, if you carry
# what the NPC wants, or what else you have on).
READ_ONLY = frozenset({STATUS, INVENTORY, QUESTS, HELP, CHANNELS})

REPEAT_LAST = "!!"
#  Typed alone, re-runs the player's last command sent the same way (channel
#  or DM) — fighting today is `!atacar x` over and over, and the T-Deck's
#  keyboard makes every character count.


@dataclass
class Command:
    """A parsed player command, ready for the dispatcher."""
    verb: str                                # canonical id (English)
    args: list[str] = field(default_factory=list)   # whitespace-split arguments
    arg_text: str = ""                       # raw remainder (for free text, e.g. a name)
    route: str = ANY                         # expected route of this verb
    keyword: str = ""                        # the keyword the player actually typed (localized)
    source: str = DM                         # how it arrived: "channel" or "dm"


def verb_for(keyword: str) -> str | None:
    """The verb a typed keyword means, or None. Compared the way names are
    (case and accents don't matter): a phone keyboard happily writes
    «misión» or «Ayuda»."""
    wanted = names.normalize(keyword)
    return next((verb for typed, verb in vocab.KEYWORDS.items()
                 if names.normalize(typed) == wanted), None)


def parse_command(text: str, *, source: str, prefix: str = DEFAULT_PREFIX) -> tuple:
    """Parse an incoming message into a command.

    `source` is the message kind: "channel" or "dm" (matches Message.kind).
    Returns a tagged tuple:
      ("command", Command) | ("chat", None) | ("empty", None) | ("error", msg)
    """
    text = (text or "").strip()
    if not text:
        return ("empty", None)

    if source == CHANNEL:
        if not text.startswith(prefix):
            return ("chat", None)               # human chatter — engine ignores
        text = text[len(prefix):].strip()
    elif text.startswith(prefix):
        # dm: the whole message is a command; tolerate a leading prefix
        text = text[len(prefix):].strip()

    if not text:                                # bare prefix, on channel or DM
        return ("error", vocab.EMPTY_AFTER_PREFIX)

    parts = text.split()
    keyword = parts[0].lower()
    verb = verb_for(keyword)
    if verb is None:
        return ("error", vocab.UNKNOWN.format(kw=keyword))

    spec = VERBS[verb]
    args = parts[1:]
    arg_text = text[len(parts[0]):].strip()
    if len(args) < spec.min_args:
        return ("error", vocab.USAGE.get(verb, f"usage: {verb}"))

    return ("command", Command(verb=verb, args=args, arg_text=arg_text,
                               route=spec.route, keyword=keyword, source=source))


# --- tiny demo: `python -m engine.commands` ---------------------------

def _demo() -> None:
    samples = [
        ("channel", "hola, alguien va al dungeon?"),
        ("channel", "!atacar goblin"),
        ("channel", "atacar goblin"),
        ("dm", "comprar espada_corta"),
        ("dm", "crear Grognak el Terrible"),
        ("dm", "inv"),
        ("dm", "comprar"),
        ("dm", "volar"),
    ]
    for source, text in samples:
        tag, payload = parse_command(text, source=source)
        origin = f"[{source}] {text!r}"
        if tag == "command":
            print(f"{origin:44} -> {tag}: {payload.verb} args={payload.args} route={payload.route}")
        else:
            print(f"{origin:44} -> {tag}: {payload if payload else ''}")


if __name__ == "__main__":
    _demo()
