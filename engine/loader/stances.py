"""Stance rules: how a creature (per encounter) or a raid treats a character,
by faction or by any condition — the "weight becomes treatment" braid."""

from __future__ import annotations

from ..errors import ContentError
from ..model import FactionStance, StanceRule

from .fields import _as_int, _str_list


# --- Factions and raids ------------------------------------------------


def _stances_from(raw: dict, ctx: str) -> dict[str, FactionStance]:
    """Parse a `[<parent>.factions.<id>]` stance table."""
    out: dict[str, FactionStance] = {}
    for fid, st in raw.get("factions", {}).items():
        targeting = st.get("targeting", "")
        if targeting not in ("", "avoid", "prefer"):
            raise ContentError(f"{ctx} [factions.{fid}]: targeting must be "
                               f"'avoid' or 'prefer', got {targeting!r}")
        out[fid] = FactionStance(hit_mod=_as_int(st.get("hit_mod", 0), "hit_mod",
                                                 f"{ctx} [factions.{fid}]"),
                                 targeting=targeting)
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
        targeting = st.get("targeting", "")
        if targeting not in ("", "avoid", "prefer"):
            raise ContentError(f"{rctx}: targeting must be 'avoid' or 'prefer', "
                               f"got {targeting!r}")
        rules.append(StanceRule(when=when, targeting=targeting,
                                hit_mod=_as_int(st.get("hit_mod", 0), "hit_mod", rctx)))
    return rules
