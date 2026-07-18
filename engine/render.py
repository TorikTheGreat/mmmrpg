"""Player-facing text rendering (localizable), shared by the dispatcher and
the guided flows so a given piece of text is formatted in exactly one place.
"""

from __future__ import annotations

from . import vocab_es as vocab
from .model import Shop
from .state import Character, WorldState


def status_line(char: Character) -> str:
    """One-line character sheet (name, hp, stats, gold)."""
    return vocab.STATUS.format(
        name=char.name, hp=char.hp, max_hp=char.max_hp,
        attack=char.attack, hit_chance=char.hit_chance, gold=char.gold)


def loc_name(world: WorldState, location: str) -> str:
    """Human-readable name of a location id (falls back to the id)."""
    loc = world.campaign.locations.get(location)
    return loc.name if loc else location


def go_options(world: WorldState, char: Character) -> str:
    """Where a character can currently `ir` — active locations except the one
    they're already in — as 'Name (id)' so they see what it is and what to type."""
    dests = [d for d in world.active_locations() if d != char.location]
    if not dests:
        return vocab.GO_NOWHERE
    listed = ", ".join(f"{loc_name(world, d)} ({d})" for d in dests)
    return vocab.GO_OPTIONS.format(options=listed)


def help_list() -> str:
    """The compact list of command names shown by a bare `ayuda` (one short line
    to fit a single LoRa payload). Per-command detail is `ayuda <comando>`."""
    names = ", ".join(usage.split()[0] for usage, _ in vocab.COMMAND_HELP.values())
    return f"{vocab.HELP_LIST_HEADER}: {names}. {vocab.HELP_DETAIL_HINT}"


def look_text(world: WorldState, char: Character) -> str:
    """Describe a character's location, who else is present, and — if there's
    a shop here — what's for sale."""
    parts: list[str] = []
    loc = world.campaign.locations.get(char.location)
    if loc:
        parts.append(f"{loc.name}: {loc.description}")
    others = [c.name for c in world.occupants(char.location) if c is not char]
    parts.append(vocab.LOOK_HERE.format(who=", ".join(others)) if others else vocab.LOOK_ALONE)
    shop = world.campaign.shop
    if shop and shop.location == char.location:
        parts.append(_shop_wares(world, shop))
    return " | ".join(parts)


def _shop_wares(world: WorldState, shop: Shop) -> str:
    lines = [vocab.SHOP_HEADER]
    for it in shop.items:
        qty = "" if it.stock is None else f" [x{world.shop_stock.get(it.id, 0)}]"
        lines.append(f"{it.name} ({it.id}) — {it.price}o{qty}")
    return "\n".join(lines)


def item_names(world: WorldState, item_ids: list[str]) -> list[str]:
    """Display names for inventory item ids (building the index once, so
    rendering is linear in the inventory size). Unknown ids fall back to the id."""
    index = world.campaign.shop.by_id() if world.campaign.shop else {}
    return [index[i].name if i in index else i for i in item_ids]
