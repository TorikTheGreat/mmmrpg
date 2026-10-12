"""The campaign file (`campaign.toml`): the persistent world, its rooms and
knobs, the equipment slots and the shops, secret channels, settlements,
raids and world placements — plus the item registry next to it (`items/`),
which the shops, the slots and the raids are checked against here.

What the campaign can check is checked here; what needs the other files (a
placement names a real NPC, a shop stands in an adventure's room, radio
names are unique against the adventures' frequencies) waits for validate.py.
"""

from __future__ import annotations

import re
from pathlib import Path

from .. import vocab
from ..errors import ContentError
from ..model import (
    ADVENTURE_FREQUENCIES, DEFAULT_ADVENTURE_CHANNEL, DEFAULT_RAID_AMOUNT, DEFAULT_RAID_CHANCE,
    DEFAULT_TURN_LIMIT, WORLD_ROOMS, Campaign, CharacterStart, Item, Raid, SecretChannel,
    Settlement, Shop, ShopOffer, World,
)
from ..state import valid_effect

from .fields import (
    _check_channel_name, _coerce_int, _locations_from, _placements_from, _read_toml,
    _require, _require_int, _str_list, _whole_int,
)
from .items import load_items
from .stances import _raid_rules, _raid_stances_from


# --- Campaign: the persistent world ------------------------------------

def load_campaign(path) -> Campaign:
    """Load the campaign: its persistent world (a flat map — no story graph),
    the starting values, the item registry (`items/` next to the file), the
    equipment slots and the shops. Adventures live in their own files."""
    raw = _read_toml(path)
    ctx = str(path)

    camp = _require(raw, "campaign", ctx)
    cid = _require(camp, "id", f"{ctx} [campaign]")
    name = _require(camp, "name", f"{ctx} [campaign]")
    key_phrase = _require(camp, "key_phrase", f"{ctx} [campaign]")
    language = str(camp.get("language", vocab.DEFAULT_LANGUAGE))
    if language not in vocab.LANGUAGES:
        raise ContentError(f"{ctx} [campaign]: language '{language}' has no vocabulary "
                           f"(available: {', '.join(vocab.LANGUAGES)})")
    # Before anything else is read: the loader measures option lists and
    # messages in the words the engine will actually send.
    vocab.use(language)

    locations = _locations_from(raw)
    wraw = _require(raw, "world", ctx)
    world = World(locations=_str_list(wraw, "locations", "[world]"), spawn=wraw.get("spawn", ""))
    if len(world.locations) > WORLD_ROOMS:
        raise ContentError(f"{ctx} [world]: {len(world.locations)} rooms, but the world has "
                           f"{WORLD_ROOMS} channels — scarce rooms keep the players together")

    character_start = _character_start_from(_require(raw, "character_start", ctx),
                                            f"{ctx} [character_start]")
    if "shop" in raw:
        # Said loudly, not ignored: the pre-2026-09-30 single shop.
        raise ContentError(f"{ctx}: `[shop]` is gone — declare the items in items/*.toml "
                           f"([[items]]) and each shop as [[shops]] with an id, a "
                           f"location and its [[shops.sells]] / [[shops.buys]]")
    items_dir = Path(path).parent / "items"
    items = load_items(items_dir)
    slots = _equipment_slots(raw, ctx)
    _check_registry(items, slots, str(items_dir))
    turn_limit = (_coerce_int(camp["turn_limit"], "turn_limit", f"{ctx} [campaign]")
                  if "turn_limit" in camp else DEFAULT_TURN_LIMIT)
    secret_channels = _secret_channels_from(raw, ctx)
    settlements = _settlements_from(raw, ctx, secret_channels)

    campaign = Campaign(
        id=cid, name=name, description=camp.get("description", ""), key_phrase=key_phrase,
        world=world, locations=locations, character_start=character_start,
        items=items, equipment_slots=slots, shops=_shops_from(raw, ctx, items),
        npcs=_placements_from(raw, ctx), raids=_raids_from(raw, ctx),
        secret_channels=secret_channels, settlements=settlements,
        turn_limit=turn_limit, welcome=str(camp.get("welcome", "")), language=language,
        adventure_channel=str(camp.get("adventure_channel", DEFAULT_ADVENTURE_CHANNEL)),
    )
    _check_adventure_channel(campaign.adventure_channel, ctx)
    _validate_campaign(campaign, ctx)
    return campaign


def _character_start_from(cs: dict, ctx: str) -> CharacterStart:
    return CharacterStart(
        max_hp=_require_int(cs, "max_hp", ctx),
        gold=_require_int(cs, "gold", ctx),
        attack=_require_int(cs, "attack", ctx),
        hit_chance=_require_int(cs, "hit_chance", ctx),
        stealth=_coerce_int(cs.get("stealth", 0), "stealth", ctx),
        perception=_coerce_int(cs.get("perception", 0), "perception", ctx),
        initiative=_coerce_int(cs.get("initiative", 0), "initiative", ctx),
        default_description=cs.get("default_description", ""),
    )


def _equipment_slots(raw: dict, ctx: str) -> list[str]:
    """`[equipment] slots = ["arma", ...]`: the kinds of equipment this
    campaign has — one worn item per slot. Absent: no equipment at all."""
    eq = raw.get("equipment", {})
    if not isinstance(eq, dict):
        raise ContentError(f"{ctx}: `equipment` is a table — [equipment] with "
                           f"slots = [...]")
    unknown = sorted(k for k in eq if k != "slots")
    if unknown:
        raise ContentError(f"{ctx} [equipment]: unknown field(s) {unknown} — it takes `slots`")
    slots = _str_list(eq, "slots", f"{ctx} [equipment]")
    if any(not s for s in slots) or len(set(slots)) != len(slots):
        raise ContentError(f"{ctx} [equipment]: slots must be distinct, non-empty names")
    return slots


def _check_registry(items: dict[str, Item], slots: list[str], ctx: str) -> None:
    """What the registry names must exist: a slot the campaign declares,
    and the items a `use` gives or takes."""
    for iid, item in items.items():
        if item.slot and item.slot not in slots:
            raise ContentError(f"{ctx} item '{iid}': unknown slot '{item.slot}' (the "
                               f"campaign's [equipment] slots: {slots})")
        if item.use is not None:
            _check_items_exist(item.use.give_items + item.use.take_items, items,
                               f"{ctx} item '{iid}' [use]")


def _check_items_exist(named: list[str], items: dict[str, Item], ctx: str) -> None:
    """Every id in `named` is a registered item — the one refusal every
    reference to an item goes through."""
    for item in named:
        if item not in items:
            raise ContentError(f"{ctx}: unknown item '{item}' (registered in items/: "
                               f"{sorted(items)})")


# What a `[[shops]]` entry may say; anything else is refused by name.
SHOP_FIELDS = ("id", "location", "sells", "buys")


def _shops_from(raw: dict, ctx: str, items: dict[str, Item]) -> dict[str, Shop]:
    """The `[[shops]]`: each stands in one room and lists what it sells
    (`[[shops.sells]]`: item, price, stock) and buys (`[[shops.buys]]`:
    item, price). Where it stands is checked by validate.py — it may be an
    adventure's room."""
    shops = raw.get("shops", [])
    if not isinstance(shops, list) or not all(isinstance(sh, dict) for sh in shops):
        raise ContentError(f"{ctx}: `shops` must be an array of tables — write each "
                           f"shop as [[shops]], not [shops]")
    out: dict[str, Shop] = {}
    for sh in shops:
        sid = _require(sh, "id", f"{ctx} [[shops]]")
        sctx = f"{ctx} shop '{sid}'"
        unknown = sorted(k for k in sh if k not in SHOP_FIELDS)
        if unknown:
            # A `[[shops.buy]]` typo would otherwise drop the buying silently.
            raise ContentError(f"{sctx}: unknown field(s) {unknown} — a shop takes "
                               f"{', '.join(SHOP_FIELDS)}")
        if sid in out:
            raise ContentError(f"{ctx}: duplicate shop id '{sid}'")
        shop = Shop(id=sid, location=str(_require(sh, "location", sctx)),
                    sells=_offers(sh, "sells", sctx, items),
                    buys=_offers(sh, "buys", sctx, items))
        if not shop.sells and not shop.buys:
            raise ContentError(f"{sctx}: sells nothing and buys nothing")
        other = next((o for o in out.values() if o.location == shop.location), None)
        if other is not None:
            # `comprar`/`vender` act on THE shop of your room: two would make
            # every purchase ambiguous.
            raise ContentError(f"{sctx}: '{shop.location}' already has shop '{other.id}' "
                               f"— one shop per room")
        out[sid] = shop
    return out


def _offers(sh: dict, key: str, ctx: str, items: dict[str, Item]) -> list[ShopOffer]:
    """One side of a shop (`sells` or `buys`), every item registered and
    listed once."""
    fields = ("item", "price", "stock") if key == "sells" else ("item", "price")
    octx = f"{ctx} [[shops.{key}]]"
    entries = sh.get(key, [])
    if not isinstance(entries, list):
        raise ContentError(f"{octx}: `{key}` must be an array of tables "
                           f"([[shops.{key}]] with {', '.join(fields)}), got {entries!r}")
    out: list[ShopOffer] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ContentError(f"{octx}: each entry is a table ({', '.join(fields)}), "
                               f"got {entry!r}")
        unknown = sorted(k for k in entry if k not in fields)
        if unknown:
            raise ContentError(f"{octx}: unknown field(s) {unknown} — it takes "
                               f"{', '.join(fields)}")
        item = str(_require(entry, "item", octx))
        _check_items_exist([item], items, octx)
        if any(o.item == item for o in out):
            raise ContentError(f"{octx}: lists '{item}' twice")
        price = _whole_int(_require(entry, "price", f"{octx} '{item}'"), "price",
                           f"{octx} '{item}'")
        stock = (_whole_int(entry["stock"], "stock", f"{octx} '{item}'")
                 if "stock" in entry else None)
        if price < 0 or (stock is not None and stock < 0):
            raise ContentError(f"{octx} '{item}': price and stock can't be negative")
        out.append(ShopOffer(item=item, price=price, stock=stock))
    return out


def _secret_channels_from(raw: dict, ctx: str) -> dict[str, SecretChannel]:
    out = {}
    for scid, sc in raw.get("secret_channels", {}).items():
        scctx = f"{ctx} [secret_channels.{scid}]"
        out[scid] = SecretChannel(
            id=scid, name=_require(sc, "name", scctx),
            description=sc.get("description", ""),
            keep=_str_list(sc, "keep", scctx),
        )
        _check_channel_name(out[scid].name, scctx)
    return out


def _settlements_from(raw: dict, ctx: str,
                      secret_channels: dict[str, SecretChannel]) -> dict[str, Settlement]:
    out = {}
    for stid, st in raw.get("settlements", {}).items():
        stctx = f"{ctx} [settlements.{stid}]"
        out[stid] = Settlement(
            id=stid, name=_require(st, "name", stctx),
            description=st.get("description", ""),
            region=_require(st, "region", stctx),
            faction=_require(st, "faction", stctx),
            found_when=_str_list(st, "found_when", stctx),
            keep=_str_list(st, "keep", stctx),
        )
        # The id doubles as the room id AND the provisioned channel name
        # (rooms are named by id on the radio), so both id and display name
        # must fit the radio cap.
        _check_channel_name(stid, stctx)
        _check_channel_name(out[stid].name, stctx)
        if not out[stid].found_when:
            raise ContentError(f"{stctx}: needs `found_when` — a settlement is "
                               f"the PRIZE of a chain, never free")
        if stid in secret_channels:
            # Both systems keep their live state in world.secrets by id: a
            # shared id would silently alias PSK, holders and rotation.
            raise ContentError(f"{stctx}: its id collides with a secret channel")
    return out


def _check_adventure_channel(base: str, ctx: str) -> None:
    """The generic adventure frequencies are `<base>1`, `<base>2`: typed by
    players into the radio app, so plain lowercase, and short enough to
    carry a digit."""
    if not re.fullmatch(r"[a-z0-9]+", base):
        raise ContentError(f"{ctx} [campaign]: adventure_channel '{base}' must be lowercase "
                           f"letters and digits only — players type it into their radio app")
    # The highest-numbered frequency is the longest name: if it fits, all do.
    longest = f"{base}{ADVENTURE_FREQUENCIES}"
    _check_channel_name(longest, f"{ctx} [campaign] adventure_channel (+ number)")


def _validate_campaign(c: Campaign, ctx: str) -> None:
    """Check the world: it has rooms, they all resolve, and what stands or
    passes in it is there. There is no graph to check — the world is a flat,
    persistent map; story graphs belong to adventures."""
    if not c.world.locations:
        raise ContentError(f"{ctx} [world]: needs at least one location")
    for loc in c.world.locations:
        if loc not in c.locations:
            raise ContentError(f"{ctx} [world]: location '{loc}' is not in [locations]")
        _check_channel_name(loc, f"{ctx} [world]")
    if c.world.spawn and c.world.spawn not in c.world.locations:
        raise ContentError(
            f"{ctx} [world]: spawn '{c.world.spawn}' is not one of the world's locations")
    for p in c.npcs:
        if p.location not in c.world.locations:
            raise ContentError(
                f"{ctx} [[npcs]]: '{p.npc}' placed in '{p.location}', which is not one "
                f"of the world's locations")
    for r in c.raids:
        for loc in r.locations:
            if loc not in c.world.locations:
                raise ContentError(
                    f"{ctx} raid '{r.id}': passes through '{loc}', which is not one "
                    f"of the world's locations")
        if not r.locations:
            raise ContentError(f"{ctx} raid '{r.id}': needs at least one location")
        _check_items_exist(r.take_items, c.items, f"{ctx} raid '{r.id}' take_items")
    for stid, st in c.settlements.items():
        if st.region not in c.world.locations:
            raise ContentError(f"{ctx} [settlements.{stid}]: region '{st.region}' is "
                               f"not one of the world's locations")
        if stid in c.locations:
            raise ContentError(f"{ctx} [settlements.{stid}]: its id collides with an "
                               f"existing world room — the founded room could never "
                               f"be told apart")


def _raids_from(raw: dict, ctx: str) -> list[Raid]:
    """Parse the campaign's `[[raids]]` — bands that pass through the world."""
    out: list[Raid] = []
    seen: set[str] = set()
    for r in raw.get("raids", []):
        rid = _require(r, "id", f"{ctx} [[raids]]")
        rctx = f"{ctx} raid '{rid}'"
        if rid in seen:
            # The runtime schedule is keyed by id: a duplicate would silently
            # never fire (the twins fight over one next-pass slot).
            raise ContentError(f"{ctx}: duplicate raid id '{rid}'")
        seen.add(rid)
        amount = str(r.get("amount", DEFAULT_RAID_AMOUNT))
        if not valid_effect(amount):
            raise ContentError(f"{rctx}: malformed amount '{amount}' (use 3, 1d6, 2d4)")
        factions = _raid_stances_from(r, rctx)
        rules = _raid_rules(r, rctx)
        every = _require_int(r, "every", rctx)
        if every <= 0:
            # `every = 0` would fire on every poll tick: an airtime flood and
            # a total gold drain from one typo.
            raise ContentError(f"{rctx}: 'every' must be positive seconds, got {every}")
        out.append(Raid(
            id=rid, description=_require(r, "description", rctx),
            locations=_str_list(r, "locations", rctx),
            every=every,
            chance=_coerce_int(r.get("chance", DEFAULT_RAID_CHANCE), "chance", rctx),
            amount=amount, take_items=_str_list(r, "take_items", rctx),
            factions=factions, stances=rules,
        ))
    return out
