"""The campaign file (`campaign.toml`): the persistent world, its rooms and
knobs, the shop, secret channels, settlements, raids and world placements."""

from __future__ import annotations

import re

from ..errors import ContentError
from .. import vocab
from ..model import (
    EQUIPMENT_SLOTS, WORLD_ROOMS, Campaign, CharacterStart, Location, NpcPlacement, Raid,
    RaidRule, RaidStance, SecretChannel, Settlement, Shop, ShopItem, World,
)

from .fields import (
    _as_int, _check_channel_name, _read_toml, _require, _require_int, _str_list,
    _valid_expr,
)


# --- shared pieces -----------------------------------------------------


def _locations_from(raw: dict) -> dict[str, Location]:
    return {
        lid: Location(id=lid, name=l.get("name", lid), description=l.get("description", ""))
        for lid, l in raw.get("locations", {}).items()
    }


def _placements_from(raw: dict, ctx: str) -> list[NpcPlacement]:
    """Parse a `[[npcs]]` placement list (who stands where)."""
    return [
        NpcPlacement(npc=_require(p, "npc", f"{ctx} [[npcs]]"),
                     location=_require(p, "location", f"{ctx} [[npcs]]"))
        for p in raw.get("npcs", [])
    ]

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

    cs = _require(raw, "character_start", ctx)
    csctx = f"{ctx} [character_start]"
    character_start = CharacterStart(
        max_hp=_require_int(cs, "max_hp", csctx),
        gold=_require_int(cs, "gold", csctx),
        attack=_require_int(cs, "attack", csctx),
        hit_chance=_require_int(cs, "hit_chance", csctx),
        stealth=_as_int(cs.get("stealth", 0), "stealth", csctx),
        perception=_as_int(cs.get("perception", 0), "perception", csctx),
        initiative=_as_int(cs.get("initiative", 0), "initiative", csctx),
        default_description=cs.get("default_description", ""),
    )

    shop = None
    if "shop" in raw:
        s = raw["shop"]
        items = []
        for it in s.get("items", []):
            iid = _require(it, "id", f"{ctx} [[shop.items]]")
            props = {k: v for k, v in it.items() if k not in ("id", "name", "price", "stock")}
            if "heal" in props:
                # `usar` applies it: validate now, not mid-fight.
                heal = _as_int(props["heal"], "heal", f"{ctx} shop item '{iid}'")
                if heal <= 0:
                    raise ContentError(f"{ctx} shop item '{iid}': heal must be positive")
                props["heal"] = heal
            _check_equipment(props, f"{ctx} shop item '{iid}'")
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
    secret_channels = {}
    for scid, sc in raw.get("secret_channels", {}).items():
        scctx = f"{ctx} [secret_channels.{scid}]"
        secret_channels[scid] = SecretChannel(
            id=scid, name=_require(sc, "name", scctx),
            description=sc.get("description", ""),
            keep=_str_list(sc, "keep", scctx),
        )
        _check_channel_name(secret_channels[scid].name, scctx)
    names = [sc.name for sc in secret_channels.values()]
    for dup in {n for n in names if names.count(n) > 1}:
        # Two secrets sharing a radio name: deliveries and `canales` lines
        # become indistinguishable, and someone WILL paste the wrong key.
        raise ContentError(f"{ctx}: two secret channels share the name '{dup}'")

    settlements = {}
    for stid, st in raw.get("settlements", {}).items():
        stctx = f"{ctx} [settlements.{stid}]"
        settlements[stid] = Settlement(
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
        _check_channel_name(settlements[stid].name, stctx)
        if not settlements[stid].found_when:
            raise ContentError(f"{stctx}: needs `found_when` — a settlement is "
                               f"the PRIZE of a chain, never free")
        if stid in secret_channels:
            # Both systems keep their live state in world.secrets by id: a
            # shared id would silently alias PSK, holders and rotation.
            raise ContentError(f"{stctx}: its id collides with a secret channel")
    # Radio names must be unique across everything keyed: secret channels go
    # by display name, settlements by id (the room convention).
    keyed_names = names + list(settlements)
    for dup in {n for n in keyed_names if keyed_names.count(n) > 1}:
        raise ContentError(f"{ctx}: two keyed channels share the name '{dup}'")

    campaign = Campaign(
        id=cid, name=name, description=camp.get("description", ""), key_phrase=key_phrase,
        world=world, locations=locations, character_start=character_start,
        shop=shop, npcs=_placements_from(raw, ctx), raids=_raids_from(raw, ctx),
        secret_channels=secret_channels, settlements=settlements,
        turn_limit=turn_limit, welcome=str(camp.get("welcome", "")), language=language,
        adventure_channel=str(camp.get("adventure_channel", "aventura")),
    )
    base = campaign.adventure_channel
    if not re.fullmatch(r"[a-z0-9]+", base):
        raise ContentError(f"{ctx} [campaign]: adventure_channel '{base}' must be lowercase "
                           f"letters and digits only — players type it into their radio app")
    _check_channel_name(f"{base}9", f"{ctx} [campaign] adventure_channel (+ number)")
    _validate_campaign(campaign, ctx)
    return campaign


def _check_equipment(props: dict, ctx: str) -> None:
    """Equipment (`slot`) and usables (`heal`) are distinct kinds (Marco,
    2026-09-24): an item is one or the other, and a slot's bonus prop is only
    meaningful on an item worn in that slot."""
    slot = props.get("slot")
    if slot is None:
        stray = [p for p in EQUIPMENT_SLOTS.values() if p in props]
        if stray:
            raise ContentError(f"{ctx}: `{stray[0]}` only works on equipment — add "
                               f"`slot` ({sorted(EQUIPMENT_SLOTS)})")
        return
    if slot not in EQUIPMENT_SLOTS:
        raise ContentError(f"{ctx}: unknown slot '{slot}' (known: {sorted(EQUIPMENT_SLOTS)})")
    if "heal" in props:
        raise ContentError(f"{ctx}: an item is equipment (`slot`) or usable (`heal`), "
                           f"not both")
    bonus = EQUIPMENT_SLOTS[slot]
    if bonus in props:
        value = _as_int(props[bonus], bonus, ctx)
        if value <= 0:
            raise ContentError(f"{ctx}: {bonus} must be positive")
        props[bonus] = value
    for other_slot, other in EQUIPMENT_SLOTS.items():
        if other_slot != slot and other in props:
            raise ContentError(f"{ctx}: `{other}` belongs to slot '{other_slot}', not '{slot}'")


def _validate_campaign(c: Campaign, ctx: str) -> None:
    """Check the world: it has rooms, they all resolve, and the shop stands in
    one of them. There is no graph to check — the world is a flat, persistent
    map; story graphs belong to adventures."""
    if not c.world.locations:
        raise ContentError(f"{ctx} [world]: needs at least one location")
    for loc in c.world.locations:
        if loc not in c.locations:
            raise ContentError(f"{ctx} [world]: location '{loc}' is not in [locations]")
        _check_channel_name(loc, f"{ctx} [world]")
    if c.world.spawn and c.world.spawn not in c.world.locations:
        raise ContentError(
            f"{ctx} [world]: spawn '{c.world.spawn}' is not one of the world's locations")
    if c.shop and c.shop.location not in c.world.locations:
        raise ContentError(
            f"{ctx} [shop]: location '{c.shop.location}' is not one of the world's locations")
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
        amount = str(r.get("amount", "1d6"))
        if not _valid_expr(amount):
            raise ContentError(f"{rctx}: malformed amount '{amount}' (use 3, 1d6, 2d4)")
        stances = {fid: RaidStance(chance_mod=_as_int(st.get("chance_mod", 0),
                                                     "chance_mod", f"{rctx} [factions.{fid}]"))
                   for fid, st in r.get("factions", {}).items()}
        rules = [RaidRule(when=_str_list(st, "when", f"{rctx} [stances #{i + 1}]"),
                          chance_mod=_as_int(st.get("chance_mod", 0), "chance_mod",
                                             f"{rctx} [stances #{i + 1}]"))
                 for i, st in enumerate(r.get("stances", []))]
        for i, rule in enumerate(rules):
            if not rule.when:
                raise ContentError(f"{rctx} [stances #{i + 1}]: needs `when` — an "
                                   f"unconditional attitude belongs in [factions]")
        every = _require_int(r, "every", rctx)
        if every <= 0:
            # `every = 0` would fire on every poll tick: an airtime flood and
            # a total gold drain from one typo.
            raise ContentError(f"{rctx}: 'every' must be positive seconds, got {every}")
        out.append(Raid(
            id=rid, description=_require(r, "description", rctx),
            locations=_str_list(r, "locations", rctx),
            every=every,
            chance=_as_int(r.get("chance", 50), "chance", rctx),
            amount=amount, factions=stances, stances=rules,
        ))
    return out
