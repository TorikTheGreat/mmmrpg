"""Stance rules: how a creature (per encounter) or a raid treats a character,
by faction (`[...factions.<id>]`) or by any condition (`[[...stances]]`) —
the "weight becomes treatment" braid. Read by adventures.py (encounters) and
campaign.py (raids); both kinds share one shape: a faction table plus
conditional rules that need `when`."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from ..errors import ContentError
from ..model import TARGETINGS, FactionStance, RaidRule, RaidStance, StanceRule

from .fields import _coerce_int, _str_list

T = TypeVar("T")


def _faction_table(raw: dict, ctx: str, build: Callable[[dict, str], T]) -> dict[str, T]:
    """A `[<parent>.factions.<id>]` table, each entry made by `build(entry, ctx)`."""
    return {fid: build(st, f"{ctx} [factions.{fid}]")
            for fid, st in raw.get("factions", {}).items()}


def _conditional(raw: dict, ctx: str, refusal: str,
                 build: Callable[[list[str], dict, str], T]) -> list[T]:
    """The `[[<parent>.stances]]` rules, each made by `build(when, entry, ctx)`.
    Every one needs `when` — without it, it is unconditional and belongs in
    `[factions]`; `refusal` words that error."""
    rules = []
    for i, st in enumerate(raw.get("stances", [])):
        rctx = f"{ctx} [stances #{i + 1}]"
        when = _str_list(st, "when", rctx)
        if not when:
            raise ContentError(f"{rctx}: {refusal} belongs in [factions]")
        rules.append(build(when, st, rctx))
    return rules


# --- Creatures (per encounter) -----------------------------------------

def _stances_from(raw: dict, ctx: str) -> dict[str, FactionStance]:
    """Parse a `[<parent>.factions.<id>]` stance table."""
    return _faction_table(raw, ctx, lambda st, fctx: FactionStance(
        targeting=_targeting(st, fctx), hit_mod=_hit_mod(st, fctx)))


def _stance_rules(raw: dict, ctx: str) -> list[StanceRule]:
    """Conditional stances (`[[...stances]]` with `when` + the stance fields)."""
    return _conditional(
        raw, ctx, "needs `when` conditions — an unconditional stance",
        lambda when, st, rctx: StanceRule(when=when, targeting=_targeting(st, rctx),
                                          hit_mod=_hit_mod(st, rctx)))


def _hit_mod(st: dict, ctx: str) -> int:
    return _coerce_int(st.get("hit_mod", 0), "hit_mod", ctx)


def _targeting(st: dict, ctx: str) -> str:
    targeting = st.get("targeting", "")
    if targeting not in TARGETINGS:
        named = " or ".join(repr(t) for t in TARGETINGS if t)    # "" is the default
        raise ContentError(f"{ctx}: targeting must be {named}, got {targeting!r}")
    return targeting


# --- Raids -------------------------------------------------------------

def _raid_stances_from(raw: dict, ctx: str) -> dict[str, RaidStance]:
    """Parse a raid's `[factions.<id>]` table (a chance_mod per faction)."""
    return _faction_table(raw, ctx, lambda st, fctx: RaidStance(
        chance_mod=_chance_mod(st, fctx)))


def _raid_rules(raw: dict, ctx: str) -> list[RaidRule]:
    """A raid's conditional attitudes (`[[stances]]` with `when` + chance_mod)."""
    return _conditional(
        raw, ctx, "needs `when` — an unconditional attitude",
        lambda when, st, rctx: RaidRule(when=when, chance_mod=_chance_mod(st, rctx)))


def _chance_mod(st: dict, ctx: str) -> int:
    return _coerce_int(st.get("chance_mod", 0), "chance_mod", ctx)
