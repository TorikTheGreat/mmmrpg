"""Player-facing text rendering (localizable), shared by the dispatcher and
the guided flows so a given piece of text is formatted in exactly one place.
"""

from __future__ import annotations

from . import stealth
from . import vocab_es as vocab
from .model import EQUIPMENT_SLOTS, Shop
from .state import Character, WorldState


def status_line(world: WorldState, char: Character) -> str:
    """One-line character sheet (name, hp, stats, gold, faction if any)."""
    line = vocab.STATUS.format(
        name=char.name, hp=char.hp, max_hp=char.max_hp,
        attack=world.attack_of(char), hit_chance=char.hit_chance, gold=char.gold,
        stealth=char.stealth, perception=char.perception, initiative=char.initiative)
    for slot in EQUIPMENT_SLOTS:
        worn = world.equipped_item(char, slot)
        if worn:
            line += vocab.STATUS_EQUIPPED.format(slot=slot, item=worn.name)
    faction = world.factions.get(char.faction)
    if faction:
        line += vocab.STATUS_FACTION.format(faction=faction.name)
    if char.location:
        # Some players play from the DM view alone (the T-Deck's channel view
        # is chaotic): the sheet must say where you stand.
        line += vocab.STATUS_PLACE.format(place=loc_ref(world, char.location))
    return line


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
    return f"{name} (canal {label})"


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
    extra = f", canal {label}" if label and label != dest else ""
    return f"{loc_name(world, dest)} ({dest}{extra})"


def help_list() -> str:
    """The compact list of command names shown by a bare `ayuda` (one short line
    to fit a single LoRa payload). Per-command detail is `ayuda <comando>`."""
    names = ", ".join(usage.split()[0] for usage, _ in vocab.COMMAND_HELP.values())
    return f"{vocab.HELP_LIST_HEADER}: {names}. {vocab.HELP_DETAIL_HINT}"


def look_text(world: WorldState, node: str, char: Character) -> str:
    """Describe a character's location: who else is present, what creatures,
    who to talk to, where you can go, and what's for sale. `node` is the
    viewer: hidden occupants show up only for whoever noticed them (mirar
    tells you what YOU know). One fact per line, so a long look splits
    cleanly across packets."""
    parts: list[str] = []
    loc = world.location(char.location)
    if loc:
        parts.append(f"{loc_ref(world, char.location)}: {loc.description}")
    others = [c.name for n, c in sorted(world.characters.items())
              if c.location == char.location and c is not char
              and stealth.visible_to(node, c, n)]
    parts.append(vocab.LOOK_HERE.format(who=", ".join(others)) if others else vocab.LOOK_ALONE)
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
    parts.append(go_options(world, char))       # the exits: never make them guess
    shop = world.campaign.shop
    if shop and shop.location == char.location:
        parts.append(_shop_wares(world, shop))
    return "\n".join(parts)


def _shop_wares(world: WorldState, shop: Shop) -> str:
    lines = [vocab.SHOP_HEADER]
    for it in shop.items:
        qty = "" if it.stock is None else f" [x{world.shop_stock.get(it.id, 0)}]"
        lines.append(f"{it.name} ({it.id}): {it.price}o{qty}")
    return "\n".join(lines)


def format_effects(effects: dict) -> str:
    """Effects as the short player-facing summary ("PV máx +1d4, Oro -5")."""
    return ", ".join(f"{vocab.STAT_LABELS.get(stat, stat)} {expr}"
                     for stat, expr in effects.items())


def inventory_names(world: WorldState, char: Character) -> list[str]:
    """The inventory as shown: display names, equipment on marked in use."""
    worn = {world.equipped_item(char, slot).id for slot in EQUIPMENT_SLOTS
            if world.equipped_item(char, slot)}
    shown, marked = [], set()
    for item_id, name in zip(char.inventory, item_names(world, char.inventory)):
        if item_id in worn and item_id not in marked:
            marked.add(item_id)          # one copy is on; a spare is just carried
            name = vocab.INVENTORY_IN_USE.format(item=name)
        shown.append(name)
    return shown


def item_names(world: WorldState, item_ids: list[str]) -> list[str]:
    """Display names for inventory item ids (building the index once, so
    rendering is linear in the inventory size). Unknown ids fall back to the id."""
    index = world.campaign.shop.by_id() if world.campaign.shop else {}
    return [index[i].name if i in index else i for i in item_ids]
