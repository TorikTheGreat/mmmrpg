"""Load and validate content (campaign + origins) from TOML.

Rule: validate on load and fail with a readable `ContentError`, instead of
blowing up later. The checks are the ones we were doing by hand: connected
graph, existing ids, well-formed effects.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from pathlib import Path

from .errors import ContentError
from .model import (
    STATS, Adventure, Campaign, Chapter, CharacterStart, Edge, Encounter, Location,
    Monster, Origin, OriginOption, OriginStep, Shop, ShopItem, World,
)

# Effect grammar: "<sign><value>", value is an integer or an NdM die.
_EFFECT_RE = re.compile(r"^[+-]?(\d+|\d*d\d+)$")


# --- helpers -----------------------------------------------------------

def _read_toml(path) -> dict:
    p = Path(path)
    try:
        with p.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise ContentError(f"content file not found: {p}")
    except OSError as e:
        raise ContentError(f"cannot read content file {p}: {e}")
    except tomllib.TOMLDecodeError as e:
        raise ContentError(f"{p}: invalid TOML — {e}")


def _require(d: dict, key: str, ctx: str):
    """Return `d[key]`, or raise a ContentError naming the missing field."""
    if key not in d:
        raise ContentError(f"{ctx}: missing required field '{key}'")
    return d[key]


def _as_int(value, key: str, ctx: str) -> int:
    """Coerce a content value to int, or raise a readable ContentError."""
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ContentError(f"{ctx}: field '{key}' must be an integer, got {value!r}")


def _require_int(d: dict, key: str, ctx: str) -> int:
    """Require `key` and coerce its value to int."""
    return _as_int(_require(d, key, ctx), key, ctx)


def _reachable(start: str, successors: Callable[[str], list[str]]) -> set[str]:
    """Nodes reachable from `start`; `successors(node)` yields its out-neighbors."""
    seen: set[str] = set()
    frontier = [start]
    while frontier:
        n = frontier.pop()
        if n in seen:
            continue
        seen.add(n)
        frontier += successors(n)
    return seen


# --- shared pieces -----------------------------------------------------

def _locations_from(raw: dict) -> dict[str, Location]:
    return {
        lid: Location(id=lid, name=l.get("name", lid), description=l.get("description", ""))
        for lid, l in raw.get("locations", {}).items()
    }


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
            loot_gold=_as_int(m.get("loot_gold", 0), "loot_gold", mctx),
            description=m.get("description", ""),
        )
    return out


# --- Campaign: the persistent world ------------------------------------

def load_campaign(path) -> Campaign:
    """Load the campaign: its persistent world (a flat map — no story graph),
    the starting values and the shop. Adventures live in their own files."""
    raw = _read_toml(path)
    ctx = str(path)

    camp = _require(raw, "campaign", ctx)
    cid = _require(camp, "id", f"{ctx} [campaign]")
    name = _require(camp, "name", f"{ctx} [campaign]")
    key_phrase = _require(camp, "key_phrase", f"{ctx} [campaign]")

    locations = _locations_from(raw)
    wraw = _require(raw, "world", ctx)
    world = World(locations=list(wraw.get("locations", [])), spawn=wraw.get("spawn", ""))

    cs = _require(raw, "character_start", ctx)
    csctx = f"{ctx} [character_start]"
    character_start = CharacterStart(
        max_hp=_require_int(cs, "max_hp", csctx),
        gold=_require_int(cs, "gold", csctx),
        attack=_require_int(cs, "attack", csctx),
        hit_chance=_require_int(cs, "hit_chance", csctx),
        default_description=cs.get("default_description", ""),
    )

    shop = None
    if "shop" in raw:
        s = raw["shop"]
        items = []
        for it in s.get("items", []):
            iid = _require(it, "id", f"{ctx} [[shop.items]]")
            props = {k: v for k, v in it.items() if k not in ("id", "name", "price", "stock")}
            stock = (_as_int(it["stock"], "stock", f"{ctx} shop item '{iid}'")
                     if "stock" in it else None)
            items.append(ShopItem(
                id=iid, name=it.get("name", iid),
                price=_require_int(it, "price", f"{ctx} shop item '{iid}'"),
                stock=stock, props=props,
            ))
        shop = Shop(location=_require(s, "location", f"{ctx} [shop]"), items=items)

    turn_limit = (_as_int(camp["turn_limit"], "turn_limit", f"{ctx} [campaign]")
                  if "turn_limit" in camp else 120)
    campaign = Campaign(
        id=cid, name=name, description=camp.get("description", ""), key_phrase=key_phrase,
        world=world, locations=locations, character_start=character_start,
        shop=shop, turn_limit=turn_limit,
    )
    _validate_campaign(campaign, ctx)
    return campaign


def _validate_campaign(c: Campaign, ctx: str) -> None:
    """Check the world: it has rooms, they all resolve, and the shop stands in
    one of them. There is no graph to check — the world is a flat, persistent
    map; story graphs belong to adventures."""
    if not c.world.locations:
        raise ContentError(f"{ctx} [world]: needs at least one location")
    for loc in c.world.locations:
        if loc not in c.locations:
            raise ContentError(f"{ctx} [world]: location '{loc}' is not in [locations]")
    if c.world.spawn and c.world.spawn not in c.world.locations:
        raise ContentError(
            f"{ctx} [world]: spawn '{c.world.spawn}' is not one of the world's locations")
    if c.shop and c.shop.location not in c.world.locations:
        raise ContentError(
            f"{ctx} [shop]: location '{c.shop.location}' is not one of the world's locations")


# --- Bestiary: what exists in the setting ------------------------------

def load_bestiary(directory) -> dict[str, Monster]:
    """Load and merge every `*.toml` in a bestiary directory.

    The bestiary is the setting's library of *what exists*; an adventure places
    those creatures with `Encounter`s. Keeping them apart is what lets the same
    stories be reskinned — swap the bestiary, keep the adventures."""
    d = Path(directory)
    monsters: dict[str, Monster] = {}
    if not d.is_dir():
        return monsters
    for f in sorted(d.glob("*.toml")):
        for mid, m in _monsters_from(_read_toml(f), str(f)).items():
            if mid in monsters:
                raise ContentError(f"duplicate monster id '{mid}' in {f}")
            monsters[mid] = m
    return monsters


# --- Adventures: the close-ended, instanced stories --------------------

def load_adventures(directory, bestiary: dict[str, Monster] | None = None) -> dict[str, Adventure]:
    """Load every `*.toml` in an adventures directory."""
    d = Path(directory)
    out: dict[str, Adventure] = {}
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.toml")):
        a = load_adventure(f, bestiary)
        if a.id in out:
            raise ContentError(f"duplicate adventure id '{a.id}' in {f}")
        out[a.id] = a
    return out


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
            Edge(to=_require(p, "to", f"{cctx} path"), conditions=list(p.get("conditions", [])))
            for p in c.get("paths", [])
        ]
        encounters = [
            Encounter(monster=_require(e, "monster", f"{cctx} encounter"),
                      location=_require(e, "location", f"{cctx} encounter"),
                      on_death=e.get("on_death", ""))
            for e in c.get("encounters", [])
        ]
        chapters[cid] = Chapter(
            id=cid, title=c.get("title", cid), description=c.get("description", ""),
            locations=list(c.get("locations", [])), paths=paths, encounters=encounters,
            terminal=bool(c.get("terminal", False)), return_to=c.get("return_to", ""),
        )

    adventure = Adventure(
        id=aid, title=ad.get("title", aid), description=ad.get("description", ""),
        key_phrase=_require(ad, "key_phrase", actx), entry=list(ad.get("entry", [])),
        on_all_down=ad.get("on_all_down", ""),
        start_chapter=_require(ad, "start_chapter", actx), chapters=chapters,
        locations=_locations_from(raw), monsters=_monsters_from(raw, ctx),
    )
    _validate_adventure(adventure, ctx, bestiary or {})
    return adventure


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

    reachable = _reachable(a.start_chapter, lambda n: [p.to for p in a.chapters[n].paths])
    orphans = sorted(ids - reachable)
    if orphans:
        raise ContentError(f"{ctx}: chapters unreachable from '{a.start_chapter}': {orphans}")


def validate_content(campaign: Campaign, adventures: dict[str, Adventure]) -> None:
    """Cross-bundle checks that need both halves of the content at once.

    An adventure is loaded on its own (it is a portable bundle), so it cannot
    know the world's rooms. `return_to` names one, though: catch a typo here
    instead of silently falling back at the end of a session.
    """
    for aid, a in adventures.items():
        for cid, ch in a.chapters.items():
            if ch.return_to and ch.return_to not in campaign.world.locations:
                raise ContentError(
                    f"adventure '{aid}' [chapters.{cid}]: return_to '{ch.return_to}' is not one "
                    f"of the world's rooms {sorted(campaign.world.locations)}")


# --- Origins -----------------------------------------------------------

def load_origins(directory) -> dict[str, Origin]:
    """Load every `*.toml` in an origins directory."""
    d = Path(directory)
    origins: dict[str, Origin] = {}
    if not d.is_dir():
        return origins
    for f in sorted(d.glob("*.toml")):
        o = load_origin(f)
        if o.id in origins:
            raise ContentError(f"duplicate origin id '{o.id}' in {f}")
        origins[o.id] = o
    return origins


def load_origin(path) -> Origin:
    """Load and validate a single origin file."""
    raw = _read_toml(path)
    ctx = str(path)

    og = _require(raw, "origin", ctx)
    oid = _require(og, "id", f"{ctx} [origin]")
    start = _require(og, "start", f"{ctx} [origin]")

    steps: dict[str, OriginStep] = {}
    for sid, s in _require(raw, "steps", ctx).items():
        options = [
            OriginOption(
                text=_require(opt, "text", f"{ctx} [steps.{sid}] option"),
                lore=opt.get("lore", ""), effects=dict(opt.get("effects", {})),
                next=opt.get("next"),
            )
            for opt in s.get("options", [])
        ]
        steps[sid] = OriginStep(id=sid, prompt=s.get("prompt", ""), options=options)

    origin = Origin(
        id=oid, name=og.get("name", oid), intro=og.get("intro", ""), start=start, steps=steps)
    _validate_origin(origin, ctx)
    return origin


def _validate_origin(o: Origin, ctx: str) -> None:
    """Check the origin's decision graph: the start step exists, every option
    has a valid `next` (or none), effects act on known stats and are
    well-formed, and all steps are reachable."""
    if o.start not in o.steps:
        raise ContentError(
            f"{ctx}: start '{o.start}' is not a step (available: {sorted(o.steps)})")

    for sid, st in o.steps.items():
        if not st.options:
            raise ContentError(f"{ctx} [steps.{sid}]: has no options")
        for opt in st.options:
            if opt.next is not None and opt.next not in o.steps:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: option jumps to '{opt.next}', which does not exist")
            for stat, e in opt.effects.items():
                if stat not in STATS:
                    raise ContentError(
                        f"{ctx} [steps.{sid}]: effect on unknown stat '{stat}' "
                        f"(valid: {list(STATS)})")
                if not _EFFECT_RE.match(str(e)):
                    raise ContentError(
                        f"{ctx} [steps.{sid}]: malformed effect '{stat}={e}' "
                        f"(use +2, -1, +1d4)")

    reachable = _reachable(o.start, lambda n: [opt.next for opt in o.steps[n].options if opt.next])
    orphans = sorted(set(o.steps) - reachable)
    if orphans:
        raise ContentError(f"{ctx}: steps unreachable from '{o.start}': {orphans}")
