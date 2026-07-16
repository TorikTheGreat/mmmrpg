"""Carga y valida el contenido (campaña + orígenes) desde TOML.

Regla: validar al cargar y fallar con `ContentError` legible, en vez de
reventar más adelante. Los chequeos son los mismos que veníamos haciendo
a mano: grafo conectado, ids existentes, efectos bien formados.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from .errors import ContentError
from .model import (
    Campaign, Chapter, CharacterStart, Edge, Location, Monster, Origin,
    OriginOption, OriginStep, Shop, ShopItem,
)

# Stats numéricos del personaje sobre los que un efecto puede actuar.
STATS = ("max_hp", "gold", "attack", "hit_chance")
# Gramática de un efecto: "<signo><valor>", valor entero o dado NdM.
_EFFECT_RE = re.compile(r"^[+-]?(\d+|\d*d\d+)$")


# --- helpers -----------------------------------------------------------

def _read_toml(path) -> dict:
    p = Path(path)
    try:
        with p.open("rb") as f:
            return tomllib.load(f)
    except FileNotFoundError:
        raise ContentError(f"no existe el archivo: {p}")
    except tomllib.TOMLDecodeError as e:
        raise ContentError(f"{p}: TOML inválido — {e}")


def _require(d: dict, key: str, ctx: str):
    if key not in d:
        raise ContentError(f"{ctx}: falta el campo obligatorio '{key}'")
    return d[key]


# --- Campaña -----------------------------------------------------------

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
        max_hp=int(_require(cs, "max_hp", csctx)),
        gold=int(_require(cs, "gold", csctx)),
        attack=int(_require(cs, "attack", csctx)),
        hit_chance=int(_require(cs, "hit_chance", csctx)),
        default_description=cs.get("default_description", ""),
    )

    shop = None
    if "shop" in raw:
        s = raw["shop"]
        items = []
        for it in s.get("items", []):
            iid = _require(it, "id", f"{ctx} [[shop.items]]")
            props = {k: v for k, v in it.items() if k not in ("id", "name", "price")}
            items.append(ShopItem(
                id=iid, name=it.get("name", iid),
                price=int(_require(it, "price", f"{ctx} shop item '{iid}'")), props=props,
            ))
        shop = Shop(location=_require(s, "location", f"{ctx} [shop]"), items=items)

    monsters: dict[str, Monster] = {}
    for m in raw.get("monsters", []):
        mid = _require(m, "id", f"{ctx} [[monsters]]")
        mctx = f"{ctx} monster '{mid}'"
        monsters[mid] = Monster(
            id=mid, name=m.get("name", mid),
            hp=int(_require(m, "hp", mctx)), damage=int(_require(m, "damage", mctx)),
            hit_chance=int(_require(m, "hit_chance", mctx)), loot_gold=int(m.get("loot_gold", 0)),
            description=m.get("description", ""), locations=list(m.get("locations", [])),
        )

    campaign = Campaign(
        name=name, description=camp.get("description", ""), start_node=start_node,
        chapters=chapters, locations=locations, character_start=character_start,
        shop=shop, monsters=monsters,
    )
    _validate_campaign(campaign, ctx)
    return campaign


def _validate_campaign(c: Campaign, ctx: str) -> None:
    ids = set(c.chapters)
    if c.start_node not in ids:
        raise ContentError(
            f"{ctx}: start_node '{c.start_node}' no es un capítulo (existen: {sorted(ids)})")

    for cid, ch in c.chapters.items():
        for p in ch.paths:
            if p.to not in ids:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: path apunta a '{p.to}', que no existe")
        for loc in ch.locations:
            if loc not in c.locations:
                raise ContentError(
                    f"{ctx} [chapters.{cid}]: ubicación '{loc}' no está en [locations]")

    reachable: set[str] = set()
    frontier = [c.start_node]
    while frontier:
        n = frontier.pop()
        if n in reachable:
            continue
        reachable.add(n)
        frontier += [p.to for p in c.chapters[n].paths]
    orphans = sorted(ids - reachable)
    if orphans:
        raise ContentError(
            f"{ctx}: capítulos inalcanzables desde '{c.start_node}': {orphans}")

    if c.shop and c.shop.location not in c.locations:
        raise ContentError(
            f"{ctx} [shop]: location '{c.shop.location}' no está en [locations]")
    for mid, m in c.monsters.items():
        for loc in m.locations:
            if loc not in c.locations:
                raise ContentError(
                    f"{ctx} monster '{mid}': ubicación '{loc}' no está en [locations]")


# --- Orígenes ----------------------------------------------------------

def load_origins(directory) -> dict[str, Origin]:
    """Carga todos los `*.toml` de un directorio de orígenes."""
    d = Path(directory)
    origins: dict[str, Origin] = {}
    if not d.is_dir():
        return origins
    for f in sorted(d.glob("*.toml")):
        o = load_origin(f)
        origins[o.id] = o
    return origins


def load_origin(path) -> Origin:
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
    if o.start not in o.steps:
        raise ContentError(
            f"{ctx}: start '{o.start}' no es un paso (existen: {sorted(o.steps)})")

    for sid, st in o.steps.items():
        if not st.options:
            raise ContentError(f"{ctx} [steps.{sid}]: sin opciones")
        for opt in st.options:
            if opt.next is not None and opt.next not in o.steps:
                raise ContentError(
                    f"{ctx} [steps.{sid}]: opción salta a '{opt.next}', que no existe")
            for stat, e in opt.effects.items():
                if stat not in STATS:
                    raise ContentError(
                        f"{ctx} [steps.{sid}]: efecto sobre stat desconocido '{stat}' "
                        f"(válidos: {list(STATS)})")
                if not _EFFECT_RE.match(str(e)):
                    raise ContentError(
                        f"{ctx} [steps.{sid}]: efecto mal formado '{stat}={e}' "
                        f"(usa +2, -1, +1d4)")

    reachable: set[str] = set()
    frontier = [o.start]
    while frontier:
        n = frontier.pop()
        if n in reachable:
            continue
        reachable.add(n)
        frontier += [opt.next for opt in o.steps[n].options if opt.next]
    orphans = sorted(set(o.steps) - reachable)
    if orphans:
        raise ContentError(f"{ctx}: pasos inalcanzables desde '{o.start}': {orphans}")
