"""The condition language's grammar: how `not.flag.x` or
`milestones.combate.3` is read. One reading, used by everyone who meets a
condition — the runtime evaluator (`WorldState.condition_met`), chapter
edges (engine/story.py) and the loader's hygiene warnings — so a condition
can't mean one thing to the game and another to the checks.

A condition is `<verb>.<argument>`, optionally prefixed by `not.` (any number
of times). An unknown verb is simply false: content may carry aspirational
conditions for mechanics that don't exist yet.
"""

from __future__ import annotations

from . import reserved_flags

# Every verb the runtime understands (see WorldState.condition_met).
VERBS = ("flag", "has", "world", "quest", "faction", "settlement", reserved_flags.MILESTONES)
# A chapter edge is about the adventure, not a character: only these apply.
EDGE_VERBS = ("flag", "world")
# `faction.none` reads "belongs to no faction".
NO_FACTION = "none"


def split(cond: str) -> tuple[bool, str, str]:
    """(negated, verb, argument): `not.not.flag.x` -> (False, "flag", "x")."""
    negated = False
    verb, _, arg = cond.partition(".")
    while verb == "not":
        negated = not negated
        verb, _, arg = arg.partition(".")
    return negated, verb, arg


def milestone_threshold(arg: str) -> tuple[str, int] | None:
    """The argument of `milestones.<category>.<n>` as (category, n), or None
    when malformed. `isdecimal`, not `isdigit`: '²'.isdigit() is True but
    int('²') raises — a pasted superscript must read as malformed, not crash."""
    category, _, count = arg.rpartition(".")
    if not category or not count.isdecimal():
        return None
    return category, int(count)
