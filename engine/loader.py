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
    STATS, Campaign, Chapter, CharacterStart, Edge, Location, Monster, Origin,
    OriginOption, OriginStep, Shop, ShopItem,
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


# --- Campaign ----------------------------------------------------------

def load_campaign(path) -> Campaign:
    raw = _read_toml(path)
    ctx = str(path)

    camp = _require(raw, "campaign", ctx)
    name = _require(camp, "name", f"{ctx} [campaign]")
    start_node = _require(camp, "start_node", f"{ctx} [campaign]")

    locations = {
        lid: Location(id=lid, name=l.get("name", lid), description=l.get("description", ""))
        for lid, l in raw.get("locations", {}).items()
    }

    chapters: dict[str, Chapter] = {}
    for cid, c in _require(raw, "chapters", ctx).items():
        paths = [
            Edge(to=_require(p, "to", f"{ctx} [chapters.{cid}] path"),
                 conditions=list(p.get("conditions", [])))
            for p in c.get("paths", [])
        ]
        chapters[cid] = Chapter(
            id=cid, title=c.get("title", cid), description=c.get("description", ""),
            locations=list(c.get("locations", [])), paths=paths,
            terminal=bool(c.get("terminal", False)),
        )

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

    monsters: dict[str, Monster] = {}
    for m in raw.get("monsters", []):
        mid = _require(m, "id", f"{ctx} [[monsters]]")
        mctx = f"{ctx} monster '{mid}'"
        monsters[mid] = Monster(
            id=mid, name=m.get("name", mid),
            hp=_require_int(m, "hp", mctx), damage=_require_int(m, "damage", mctx),
            hit_chance=_require_int(m, "hit_chance", mctx),
            loot_gold=_as_int(m.get("loot_gold", 0), "loot_gold", mctx),
            description=m.get("description", ""), locations=list(m.get("locations", [])),
        )

    turn_limit = (_as_int(camp["turn_limit"], "turn_limit", f"{ctx} [campaign]")
                  if "turn_limit" in camp else 30)
    campaign = Campaign(
        name=name, description=camp.get("description", ""), start_node=start_node,
        chapters=chapters, locations=locations, character_start=character_start,
        shop=shop, monsters=monsters, turn_limit=turn_limit,
    )
    _validate_campaign(campaign, ctx)
    return campaign


def _validate_campaign(c: Campaign, ctx: str) -> None:
    """Check the story graph: the start node exists, every edge and location
    reference resolves, all chapters are reachable, and the shop and monster
    placements point at real locations."""
    ids = set(c.chapters)
    if c.start_node not in ids:
        raise ContentError(
            f"{ctx}: start_node '{c.start_node}' is not a chapter (available: {sorted(ids)})")

    for cid, ch in c.chapters.items():
        for p in ch.paths:
            if p.to not in ids:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: path points to '{p.to}', which does not exist")
        for loc in ch.locations:
            if loc not in c.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: location '{loc}' is not in [locations]")

    reachable = _reachable(c.start_node, lambda n: [p.to for p in c.chapters[n].paths])
    orphans = sorted(ids - reachable)
    if orphans:
        raise ContentError(
            f"{ctx}: chapters unreachable from '{c.start_node}': {orphans}")

    if c.shop and c.shop.location not in c.locations:
        raise ContentError(
            f"{ctx} [shop]: location '{c.shop.location}' is not in [locations]")
    for mid, m in c.monsters.items():
        for loc in m.locations:
            if loc not in c.locations:
                raise ContentError(
                    f"{ctx} monster '{mid}': location '{loc}' is not in [locations]")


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
