"""Player-facing text rendering (localizable), shared by the dispatcher and
the guided flows so a given piece of text is formatted in exactly one place.
"""

from __future__ import annotations

from . import stealth, vocab
from .model import Shop
from .state import Character, WorldState


def status_line(world: WorldState, char: Character, *, place: bool = True) -> str:
    """One-line character sheet (name, hp, stats, gold, what is worn,
    faction if any, and where you are — unless the caller says it another
    way, like the birth notice's «Llegas a…»). The stats are the totals the
    game plays with: base plus what is worn (`WorldState.stat_of`)."""
    line = vocab.STATUS.format(
        name=char.name, hp=char.hp, max_hp=char.max_hp, gold=char.gold,
        attack=world.stat_of(char, "attack"), hit_chance=world.stat_of(char, "hit_chance"),
        stealth=world.stat_of(char, "stealth"), perception=world.stat_of(char, "perception"),
        initiative=world.stat_of(char, "initiative"))
    for item in world.worn(char):
        line += vocab.STATUS_EQUIPPED.format(slot=item.slot, item=item.name)
    faction = world.factions.get(char.faction)
    if faction:
        line += vocab.STATUS_FACTION.format(faction=faction.name)
    if place and char.location:
        # Some players play from the DM view alone (the T-Deck's channel view
        # is chaotic): the sheet must say where you stand.
        line += vocab.STATUS_PLACE.format(place=loc_ref(world, char.location))
    return line


def is_status_sheet(text: str) -> bool:
    """Whether a received text is a `status_line` sheet — how the clients
    and scripts that only see the radio's side recognize one."""
    return all(marker in text for marker in vocab.STATUS_MARKERS)


def loc_name(world: WorldState, location: str) -> str:
    """Human-readable name of a location id (falls back to the id)."""
    loc = world.location(location)
    return loc.name if loc else location


def loc_ref(world: WorldState, location: str) -> str:
    """A location's name plus the channel carrying it — "Plaza del pueblo (plaza)".

    The stock Meshtastic app has no idea which physical channel a room rides
    (channel slots are recycled between chapters), so whenever the DM names a
    room it says the channel too — otherwise the player doesn't know where to
    type `!atacar`. The labels are host-provided (`WorldState.location_labels`);
    without one — simulator, tests — this is just the name.
    """
    name = loc_name(world, location)
    label = world.channel_label(location)
    if not label:
        return name
    if label == location:
        return f"{name} ({label})"              # a world room: its id IS its channel
    return vocab.LOC_REF_CHANNEL.format(name=name, channel=label)


def go_options(world: WorldState, char: Character) -> str:
    """Where a character can currently `ir` — active locations except the one
    they're already in — as 'Name (id)' so they see what it is and what to type."""
    dests = [d for d in world.locations_for(char) if d != char.location]
    if not dests:
        return vocab.GO_NOWHERE
    listed = ", ".join(_dest_ref(world, d) for d in dests)
    return vocab.GO_OPTIONS.format(options=listed)


def _dest_ref(world: WorldState, dest: str) -> str:
    """A destination as 'Name (id)' — what it is and what to type after `ir`.

    When a recycled slot carries the room under a different channel name (the
    player's radio keeps the names it was provisioned with), the channel is
    said too; when they match, '(id)' already names the channel."""
    label = world.channel_label(dest)
    if label and label != dest:
        return vocab.DEST_REF_CHANNEL.format(name=loc_name(world, dest), id=dest, channel=label)
    return f"{loc_name(world, dest)} ({dest})"


def help_list() -> str:
    """The compact list of command names shown by a bare `ayuda` (one short line
    to fit a single LoRa payload — with `vender` the «Comandos:» header no
    longer fit, and the list reads as one without it). Per-command detail is
    `ayuda <comando>`."""
    names = ", ".join(usage.split()[0] for usage, _ in vocab.COMMAND_HELP.values())
    return f"{names}. {vocab.HELP_DETAIL_HINT}"


def look_text(world: WorldState, node: str, char: Character) -> str:
    """Describe a character's location: who else is present, what creatures,
    who to talk to, where you can go, and what the shop here sells and
    buys. `node` is the
    viewer: hidden occupants show up only for whoever noticed them (mirar
    tells you what YOU know). One fact per line, so a long look splits
    cleanly across packets."""
    others = [c.name for n, c in sorted(world.characters.items())
              if c.location == char.location and c is not char
              and stealth.visible_to(node, n, c)]
    people = vocab.LOOK_HERE.format(who=", ".join(others)) if others else vocab.LOOK_ALONE
    parts = _room_lines(world, char, people)
    shop = world.shop_here(char)
    if shop is not None:
        parts += _shop_wares(world, shop)
    return "\n".join(parts)


def room_text(world: WorldState, char: Character) -> str:
    """A room described for EVERYONE in it (a channel broadcast), not for one
    viewer: every visible player listed, then what `mirar` would add — the
    creatures, who to talk to, the exits. `char` is any occupant; only the
    exits depend on who asks, and everyone in an adventure room shares them."""
    here = [c.name for _, c in sorted(world.characters.items())
            if c.location == char.location and c.alive and not c.sneaking]
    people = vocab.LOOK_PARTY.format(who=", ".join(here)) if here else None
    return "\n".join(_room_lines(world, char, people))


def _room_lines(world: WorldState, char: Character, people: str | None) -> list[str]:
    """What `mirar` and a room's broadcast share, one fact per line: the room
    and the channel carrying it, who is there (`people`, as the caller sees
    them), the creatures, who to talk to, and the exits (never make them
    guess)."""
    parts: list[str] = []
    loc = world.location(char.location)
    if loc:
        parts.append(f"{loc_ref(world, char.location)}: {loc.description}")
    if people:
        parts.append(people)
    inst = world.instance_for(char)
    creatures = [m.name for m in (inst.monsters.values() if inst else [])
                 if m.location == char.location and m.alive]
    if creatures:
        parts.append(vocab.LOOK_CREATURES.format(who=", ".join(creatures)))
    npcs = world.npcs_for(char)
    if npcs:
        # "Name (id)": what they're called, and what to type after `hablar`.
        listed = ", ".join(f"{n.name} ({n.id})" for n in npcs)
        parts.append(vocab.LOOK_NPCS.format(who=listed))
    parts.append(go_options(world, char))
    return parts


def _shop_wares(world: WorldState, shop: Shop) -> list[str]:
    """What the shop sells (with the live stock of the limited) and buys."""
    return shop_lines(world.campaign.items, shop, world.shop_stock.get(shop.id, {}))


def shop_lines(catalog: dict, shop: Shop, stock: dict[str, int]) -> list[str]:
    """A shop's listing, one line each — name, the id to type, the price,
    and `stock`'s count for what is limited. Shared with the loader's
    length check (at the content's opening stock)."""
    lines = []
    if shop.sells:
        lines.append(vocab.SHOP_HEADER)
    for o in shop.sells:
        left = "" if o.stock is None else vocab.SHOP_STOCK.format(n=stock.get(o.item, 0))
        lines.append(vocab.SHOP_LINE.format(name=catalog[o.item].name, id=o.item,
                                            price=o.price, stock=left))
    if shop.buys:
        lines.append(vocab.SHOP_BUYS_HEADER)
    lines += [vocab.SHOP_BUYS_LINE.format(name=catalog[o.item].name, id=o.item, price=o.price)
              for o in shop.buys]
    return lines


def format_effects(effects: dict) -> str:
    """Effects as the short player-facing summary ("PV máx +1d4, Oro -5")."""
    return ", ".join(f"{vocab.STAT_LABELS.get(stat, stat)} {expr}"
                     for stat, expr in effects.items())


def format_bonus(bonus: dict[str, int]) -> str:
    """A worn item's bonus as the player reads it ("ATQ +4, SIG -2")."""
    return ", ".join(f"{vocab.STAT_LABELS.get(stat, stat)} {n:+d}" for stat, n in bonus.items())


def item_refs(catalog: dict, item_ids: list[str], worn: frozenset = frozenset()) -> list[str]:
    """Items as the player should read them: name plus the id to type,
    repeats grouped («Poción (pocion) x2»), worn ones marked. `catalog` is
    the item registry (id -> item); unknown ids fall back to the id."""
    counts: dict[str, int] = {}
    for item_id in item_ids:
        counts[item_id] = counts.get(item_id, 0) + 1
    refs = []
    for item_id, n in counts.items():
        name = catalog[item_id].name if item_id in catalog else item_id
        template = vocab.ITEM_REF_WORN if item_id in worn else vocab.ITEM_REF
        ref = template.format(name=name, id=item_id)
        refs.append(vocab.ITEM_COUNT.format(ref=ref, n=n) if n > 1 else ref)
    return refs


def missing_items_text(catalog: dict, missing: list[str]) -> str:
    """«Te falta: Agua (agua).» — or «Te faltan: …» when more than one copy
    is missing, of one item or several."""
    template = vocab.MISSING_ITEMS_MANY if len(missing) > 1 else vocab.MISSING_ITEMS
    return template.format(items=", ".join(item_refs(catalog, missing)))


def inventory_names(world: WorldState, char: Character) -> list[str]:
    """The inventory as shown: name and id, repeats grouped, worn marked."""
    worn = frozenset(item.id for item in world.worn(char))
    return item_refs(world.campaign.items, char.inventory, worn)
