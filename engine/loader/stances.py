"""Stance rules: how a creature (per encounter) or a raid treats a character,
by faction (`[...factions.<id>]`) or by any condition (`[[...stances]]`) —
the "weight becomes treatment" braid. Read by adventures.py (encounters) and
campaign.py (raids); both kinds share one shape: a faction table plus
conditional rules that need `when`."""

from __future__ import annotations

from ..errors import ContentError
from ..model import TARGETINGS, FactionStance, RaidRule, RaidStance, StanceRule

from .fields import _coerce_int, _str_list


# --- Creatures (per encounter) -----------------------------------------

def _stances_from(raw: dict, ctx: str) -> dict[str, FactionStance]:
    """Parse a `[<parent>.factions.<id>]` stance table."""
    out: dict[str, FactionStance] = {}
    for fid, st in raw.get("factions", {}).items():
        fctx = f"{ctx} [factions.{fid}]"
        out[fid] = FactionStance(targeting=_targeting(st, fctx),
                                 hit_mod=_coerce_int(st.get("hit_mod", 0), "hit_mod", fctx))
    return out


def _stance_rules(raw: dict, ctx: str) -> list[StanceRule]:
    """Conditional stances (`[[...stances]]` with `when` + the stance fields)."""
    rules = []
    for i, st in enumerate(raw.get("stances", [])):
        rctx = f"{ctx} [stances #{i + 1}]"
        when = _str_list(st, "when", rctx)
        if not when:
            raise ContentError(f"{rctx}: needs `when` conditions — an "
                               f"unconditional stance belongs in [factions]")
        rules.append(StanceRule(when=when, targeting=_targeting(st, rctx),
                                hit_mod=_coerce_int(st.get("hit_mod", 0), "hit_mod", rctx)))
    return rules


def _targeting(st: dict, ctx: str) -> str:
    targeting = st.get("targeting", "")
    if targeting not in TARGETINGS:
        raise ContentError(f"{ctx}: targeting must be 'avoid' or 'prefer', "
                           f"got {targeting!r}")
    return targeting


# --- Raids -------------------------------------------------------------

def _raid_stances_from(raw: dict, ctx: str) -> dict[str, RaidStance]:
    """Parse a raid's `[factions.<id>]` table (a chance_mod per faction)."""
    return {fid: RaidStance(chance_mod=_coerce_int(st.get("chance_mod", 0), "chance_mod",
                                                   f"{ctx} [factions.{fid}]"))
            for fid, st in raw.get("factions", {}).items()}


def _raid_rules(raw: dict, ctx: str) -> list[RaidRule]:
    """A raid's conditional attitudes (`[[stances]]` with `when` + chance_mod)."""
    rules = []
    for i, st in enumerate(raw.get("stances", [])):
        rctx = f"{ctx} [stances #{i + 1}]"
        when = _str_list(st, "when", rctx)
        if not when:
            raise ContentError(f"{rctx}: needs `when` — an "
                               f"unconditional attitude belongs in [factions]")
        rules.append(RaidRule(when=when, chance_mod=_coerce_int(st.get("chance_mod", 0),
                                                                "chance_mod", rctx)))
    return rules
