"""The item registry (`items/*.toml`, next to `campaign.toml`): every item a
character can carry, as `[[items]]` entries — its identity, and optionally
what it does: worn as equipment (`slot` + `bonus`) or spent by `usar` (a
`use` block in the option vocabulary). Every other place content names an
item (a gift, a trade, a shop, loot, a raid) names an id from here.

What one item can check is checked here; whether its slot is one the
campaign declares, and whether the items its `use` names exist, is checked
by campaign.py once the registry and `[equipment]` are both read.
"""

from __future__ import annotations

import re

from ..errors import ContentError
from ..model import BONUS_STATS, Item

from .fields import _load_dir, _read_toml, _require, _whole_int
from .interactions import USE_FIELDS, _grant_block_from

# What an `[[items]]` entry may say. Anything else is refused by name — the
# pre-registry shop fields (`heal`, `damage`, `price`) would otherwise be
# silently ignored.
ITEM_FIELDS = ("id", "name", "description", "slot", "bonus", "use")

# An item id is typed by players (`usar pocion`) and read by conditions
# (`has.pocion`): lowercase snake_case, nothing a radio keyboard or the
# condition grammar would trip on.
ITEM_ID = re.compile(r"[a-z0-9_]+")

# What a `use` block must do at least one of: an item that does nothing
# when used breaks the player's trust (`conditions` and `consumed` alone
# do nothing).
USE_DOES = ("effects", "set_flags", "clear_flags", "set_world_flags",
            "set_adventure_flags", "give_items", "take_items", "lore", "announce")


def load_items(directory) -> dict[str, Item]:
    """Load and merge every `*.toml` in an items directory."""
    return _load_dir(directory, lambda f: _items_from(_read_toml(f), str(f)), "item")


def _items_from(raw: dict, ctx: str) -> dict[str, Item]:
    unknown = sorted(k for k in raw if k != "items")
    if unknown:
        # `[[item]]` (the singular slip) would otherwise register nothing.
        raise ContentError(f"{ctx}: unknown top-level key(s) {unknown} — an items "
                           f"file holds only [[items]] entries")
    entries = raw.get("items", [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ContentError(f"{ctx}: `items` must be an array of tables — write each "
                           f"item as [[items]], not [items]")
    out: dict[str, Item] = {}
    for it in entries:
        iid = _require(it, "id", f"{ctx} [[items]]")
        if not isinstance(iid, str) or not ITEM_ID.fullmatch(iid):
            raise ContentError(f"{ctx} [[items]]: id must be lowercase letters, digits "
                               f"and underscores (e.g. \"agua_fresca\"), got {iid!r}")
        ictx = f"{ctx} item '{iid}'"
        if iid in out:
            raise ContentError(f"{ctx}: duplicate item id '{iid}'")
        unknown = sorted(k for k in it if k not in ITEM_FIELDS)
        if unknown:
            raise ContentError(f"{ictx}: unknown field(s) {unknown} — an item takes "
                               f"{', '.join(ITEM_FIELDS)} (a price belongs to a shop; "
                               f"what it does, to `bonus` or `use`)")
        slot = str(it.get("slot", ""))
        bonus = _bonus_from(it.get("bonus", {}), ictx)
        if bonus and not slot:
            raise ContentError(f"{ictx}: `bonus` only counts while worn — add a `slot`")
        use, consumed = _use_from(it, ictx)
        if slot and use is not None:
            # Two kinds (Marco, 2026-09-24): worn with `equipar`, or spent
            # with `usar` — `usar` on equipment points to `equipar`.
            raise ContentError(f"{ictx}: an item is equipment (`slot`) or usable "
                               f"(`use`), not both")
        out[iid] = Item(id=iid, name=str(it.get("name", iid)),
                        description=str(it.get("description", "")),
                        slot=slot, bonus=bonus, use=use, consumed=consumed)
    return out


def _bonus_from(raw, ctx: str) -> dict[str, int]:
    """`bonus = { attack = 4 }`: what a worn item adds, stat by stat."""
    if not isinstance(raw, dict):
        raise ContentError(f"{ctx}: `bonus` is a table, e.g. {{ attack = 4 }}")
    out = {}
    for stat, value in raw.items():
        if stat not in BONUS_STATS:
            raise ContentError(f"{ctx}: bonus to unknown stat '{stat}' "
                               f"(valid: {list(BONUS_STATS)})")
        out[stat] = _whole_int(value, f"bonus.{stat}", ctx)
    return out


def _use_from(it: dict, ctx: str):
    """The `[items.use]` block: the option vocabulary plus `consumed`
    (spent on use unless false). Returns (block or None, consumed)."""
    if "use" not in it:
        return None, True
    raw = it["use"]
    if not isinstance(raw, dict):
        raise ContentError(f"{ctx}: `use` is a table (`[items.use]`)")
    consumed = raw.get("consumed", True)
    if not isinstance(consumed, bool):
        raise ContentError(f"{ctx} [use]: `consumed` must be true or false, got {consumed!r}")
    block = _grant_block_from({k: v for k, v in raw.items() if k != "consumed"},
                              f"{ctx} [use]", USE_FIELDS)
    if not any(getattr(block, k) for k in USE_DOES):
        raise ContentError(f"{ctx} [use]: an empty `use` does nothing when used — give it "
                           f"effects, flags, items, lore or an announce (or drop it: an "
                           f"item without `use` is simply carried)")
    return block, consumed
