"""The bestiary (what a creature IS) and adventures (instanced bundles: rooms,
chapter graph, encounters, prologue, parleys, `[abandon]`).

An adventure is a portable bundle loaded on its own, so everything here is
checked within the one file; references out of it (a world room to return
to, an NPC placed, a faction's stance) are checked by validate.py.
"""

from __future__ import annotations

from ..errors import ContentError
from ..model import (
    ADVENTURE_FREQUENCIES, MONSTER_NOTICINGS, NOTICING_SHOUT, Adventure, Chapter, Edge,
    Encounter, Monster,
)

from .campaign import _locations_from, _placements_from
from .fields import (
    _check_channel_name, _coerce_int, _keyed, _load_dir, _reachable, _read_toml, _require,
    _require_int, _str_list,
)
from .interactions import (
    ABANDON_FIELDS, _grant_block_from, _interaction_from, _validate_interaction,
)
from .stances import _stance_rules, _stances_from


# --- Bestiary: what exists in the setting ------------------------------

def load_bestiary(directory) -> dict[str, Monster]:
    """Load and merge every `*.toml` in a bestiary directory.

    The bestiary is the setting's library of *what exists*; an adventure places
    those creatures with `Encounter`s. Keeping them apart is what lets the same
    stories be reskinned — swap the bestiary, keep the adventures."""
    return _load_dir(directory, lambda f: _monsters_from(_read_toml(f), str(f)), "monster")


def _monsters_from(raw: dict, ctx: str) -> dict[str, Monster]:
    """Creature *definitions* — no placement: that belongs to an Encounter."""
    out: dict[str, Monster] = {}
    for m in raw.get("monsters", []):
        mid = _require(m, "id", f"{ctx} [[monsters]]")
        mctx = f"{ctx} monster '{mid}'"
        if mid in out:
            raise ContentError(f"{ctx}: duplicate monster id '{mid}'")
        out[mid] = Monster(
            id=mid, name=m.get("name", mid),
            hp=_require_int(m, "hp", mctx), damage=_require_int(m, "damage", mctx),
            hit_chance=_require_int(m, "hit_chance", mctx),
            loot_gold=_coerce_int(m.get("loot_gold", 0), "loot_gold", mctx),
            perception=_coerce_int(m.get("perception", 0), "perception", mctx),
            initiative=_coerce_int(m.get("initiative", 0), "initiative", mctx),
            on_noticing=_noticing(m, mctx, allowed=MONSTER_NOTICINGS,
                                  default=NOTICING_SHOUT),
            description=m.get("description", ""),
        )
    return out


def _noticing(raw: dict, ctx: str, *, allowed: tuple, default: str) -> str:
    """The `on_noticing` reaction enum, validated: a typo here would silently
    fall back to a default reaction and the designer would never know why
    their guard doesn't raise the alarm."""
    value = raw.get("on_noticing", default)
    if value not in allowed:
        raise ContentError(f"{ctx}: on_noticing must be one of {'/'.join(allowed)}, "
                           f"got {value!r}")
    return value


# --- Adventures: the close-ended, instanced stories --------------------

def load_adventures(directory, bestiary: dict[str, Monster] | None = None) -> dict[str, Adventure]:
    """Load every `*.toml` in an adventures directory."""
    return _load_dir(directory, lambda f: _keyed(load_adventure(f, bestiary)), "adventure")


def load_adventure(path, bestiary: dict[str, Monster] | None = None) -> Adventure:
    """Load and validate one adventure bundle: its chapter graph, its own rooms,
    the creatures it places, and the hook that opens it."""
    raw = _read_toml(path)
    ctx = str(path)

    ad = _require(raw, "adventure", ctx)
    aid = _require(ad, "id", f"{ctx} [adventure]")
    actx = f"{ctx} [adventure]"

    chapters: dict[str, Chapter] = {}
    for cid, c in _require(raw, "chapters", ctx).items():
        cctx = f"{ctx} [chapters.{cid}]"
        paths = [
            Edge(to=_require(p, "to", f"{cctx} path"),
                 conditions=_str_list(p, "conditions", f"{cctx} path"))
            for p in c.get("paths", [])
        ]
        encounters = [
            Encounter(monster=_require(e, "monster", f"{cctx} encounter"),
                      location=_require(e, "location", f"{cctx} encounter"),
                      on_death=e.get("on_death", ""),
                      factions=_stances_from(e, f"{cctx} encounter"),
                      stances=_stance_rules(e, f"{cctx} encounter"))
            for e in c.get("encounters", [])
        ]
        chapters[cid] = Chapter(
            id=cid, title=c.get("title", cid), description=c.get("description", ""),
            announce=str(c.get("announce", "")),
            locations=_str_list(c, "locations", cctx), paths=paths, encounters=encounters,
            npcs=_placements_from(c, cctx),
            set_world_flags=_str_list(c, "set_world_flags", cctx),
            terminal=bool(c.get("terminal", False)), return_to=c.get("return_to", ""),
        )

    prologue = None
    if "prologue" in raw:
        pr = raw["prologue"]
        pctx = f"{ctx} [prologue]"
        prologue = _interaction_from(_require(pr, "steps", pctx),
                                     _require(pr, "start", pctx), pctx)
        _validate_interaction(prologue, pctx)

    parleys = {}
    for mid, pr in raw.get("parley", {}).items():
        pctx = f"{ctx} [parley.{mid}]"
        parleys[mid] = _interaction_from(_require(pr, "steps", pctx),
                                         _require(pr, "start", pctx), pctx)
        _validate_interaction(parleys[mid], pctx, parley=True)

    channels, key_phrase = _channels_from(ad, actx)
    on_abandon = None
    if "abandon" in raw:
        on_abandon = _grant_block_from(raw["abandon"], f"{ctx} [abandon]", ABANDON_FIELDS)

    adventure = Adventure(
        id=aid, title=ad.get("title", aid), description=ad.get("description", ""),
        channels=channels, key_phrase=key_phrase, entry=_str_list(ad, "entry", actx),
        prologue=prologue, parleys=parleys,
        on_all_down=ad.get("on_all_down", ""), on_abandon=on_abandon,
        start_chapter=_require(ad, "start_chapter", actx), chapters=chapters,
        locations=_locations_from(raw), monsters=_monsters_from(raw, ctx),
    )
    _validate_adventure(adventure, ctx, bestiary or {})
    return adventure


def _channels_from(ad: dict, actx: str) -> tuple[list[str], str]:
    """An adventure's own frequencies and key, when it names them (else both
    empty: it plays on the campaign's generic ones)."""
    if "channel_base" in ad:
        # Said loudly, not ignored: the pre-2026-09-24 spelling.
        raise ContentError(f"{actx}: `channel_base` is gone — name the adventure's own "
                           f"frequencies with `channels = [...]`, or omit it to play on "
                           f"the campaign's generic ones")
    channels = _str_list(ad, "channels", actx)
    key_phrase = str(ad.get("key_phrase", ""))
    if channels:
        if len(channels) != ADVENTURE_FREQUENCIES:
            raise ContentError(f"{actx}: `channels` names {len(channels)} frequencies; "
                               f"it must name exactly {ADVENTURE_FREQUENCIES}")
        if len(set(channels)) != len(channels):
            raise ContentError(f"{actx}: `channels` repeats a name")
        for name in channels:
            _check_channel_name(name, f"{actx} channels")
    elif key_phrase:
        # Own key on the generic names: two channels called `aventura1` with
        # different keys — the radio can't tell which one it holds.
        raise ContentError(f"{actx}: an own `key_phrase` needs own `channels` names")
    return channels, key_phrase


def _validate_adventure(a: Adventure, ctx: str, bestiary: dict[str, Monster]) -> None:
    """Check the adventure's graph: the start chapter exists, every edge and
    location reference resolves, every chapter is reachable, and each encounter
    places a known creature in a room of that same chapter."""
    ids = set(a.chapters)
    if a.start_chapter not in ids:
        raise ContentError(
            f"{ctx}: start_chapter '{a.start_chapter}' is not a chapter (available: {sorted(ids)})")

    known = set(bestiary) | set(a.monsters)     # bestiary, plus this adventure's own definitions
    for cid, ch in a.chapters.items():
        for p in ch.paths:
            if p.to not in ids:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: path points to '{p.to}', which does not exist")
        for loc in ch.locations:
            if loc not in a.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: location '{loc}' is not in [locations]")
            _check_channel_name(loc, f"{ctx} [chapters.{cid}]")
        placed: set[str] = set()
        for e in ch.encounters:
            if e.monster in placed:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: places '{e.monster}' twice; one creature id can "
                    f"only be placed once per chapter (the second would silently vanish)")
            placed.add(e.monster)
            if e.monster not in known:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: encounter uses unknown monster '{e.monster}' "
                    f"(not in the bestiary nor defined here)")
            if e.location not in ch.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: encounter places '{e.monster}' in '{e.location}', "
                    f"which is not active in this chapter")
        for p in ch.npcs:
            if p.location not in ch.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: places npc '{p.npc}' in '{p.location}', "
                    f"which is not active in this chapter")

        if len(ch.locations) > ADVENTURE_FREQUENCIES:
            # One frequency per room, and the radios carry exactly this many
            # adventure slots: a third room would be announced on a
            # frequency no one has (`<base>3`).
            raise ContentError(
                f"{ctx} [chapters.{cid}]: {len(ch.locations)} rooms, but an adventure "
                f"has only {ADVENTURE_FREQUENCIES} radio frequencies per chapter")
        if not ch.terminal and not ch.locations:
            raise ContentError(
                f"{ctx} [chapters.{cid}]: a non-terminal chapter needs at least one room "
                f"(its members would have nowhere to stand)")

    if not a.entry:
        raise ContentError(
            f"{ctx} [adventure]: needs an `entry` hook — without one the engine can never "
            f"admit anyone and the adventure is unreachable")
    if a.chapters[a.start_chapter].terminal:
        raise ContentError(
            f"{ctx} [adventure]: start_chapter '{a.start_chapter}' is terminal, so the "
            f"adventure would end before anyone could play it (and never free its slots)")

    placed_anywhere = {e.monster for ch in a.chapters.values() for e in ch.encounters}
    for mid in a.parleys:
        if mid not in placed_anywhere:
            raise ContentError(f"{ctx} [parley.{mid}]: no chapter places a creature "
                               f"'{mid}' — nobody to talk to")

    reachable = _reachable(a.start_chapter, lambda n: [p.to for p in a.chapters[n].paths])
    orphans = sorted(ids - reachable)
    if orphans:
        raise ContentError(f"{ctx}: chapters unreachable from '{a.start_chapter}': {orphans}")
