"""Using and equipping items: `usar <objeto>`, `equipar <objeto>`.

What an item DOES is content: the shop entry declares its effect in `props`
(today `heal = 6` for a potion). The engine only knows how to apply the
effects it supports, and says so plainly for the rest — buying a potion that
did nothing was the trust-breaker of the 2026-09-24 playtest.

In a fight, using an item IS your action: only on your turn, and it spends
the turn (Marco's call: "¿curo o pego?" must be a real decision). Outside a
fight it is free and private.

Equipment is the other kind (Marco, 2026-09-24): an item with a `slot` is
not used but WORN — `equipar` puts it on, one per slot, and while on it
acts (a weapon's `damage` adds to ATQ: see `WorldState.attack_of`). Putting
it on follows the same rule as a potion: in a fight, on your turn, and it
spends the turn.
"""

from __future__ import annotations

from . import combat, names
from . import vocab_es as vocab
from .reply import Reply
from .model import EQUIPMENT_SLOTS
from .state import Character, WorldState


def use(world: WorldState, node: str, char: Character, query: str,
        now: float) -> list[Reply]:
    """`usar <objeto>`: apply a carried item's effect, spending it."""
    catalog = world.campaign.shop.by_id() if world.campaign.shop else {}
    carried = list(dict.fromkeys(char.inventory))          # distinct, in order
    item_id = names.find(query, [(i, catalog[i].name if i in catalog else i)
                                 for i in carried])
    if item_id is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item = catalog.get(item_id)
    name = item.name if item else item_id
    if item and item.slot:
        return [Reply("dm", node, vocab.USE_IS_EQUIPMENT.format(item=name, id=item_id))]
    heal = int(item.props.get("heal", 0)) if item else 0
    if heal <= 0:
        return [Reply("dm", node, vocab.USE_NO_EFFECT.format(item=name))]
    if char.hp >= char.max_hp:
        return [Reply("dm", node, vocab.USE_ALREADY_FULL.format(item=name))]

    fight = world.combats.get(char.location)
    in_fight = fight is not None and node in fight.order
    if in_fight and fight.order[fight.current] != node:
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    char.inventory.remove(item_id)
    before = char.hp
    char.hp = min(char.max_hp, char.hp + heal)
    gained = char.hp - before
    if not in_fight:
        return [Reply("dm", node, vocab.USE_HEALED.format(
            item=name, hp=gained, now=char.hp, max=char.max_hp))]
    # In a fight the room sees it — and the turn passes.
    return ([Reply("channel", char.location, vocab.USE_HEALED_PUBLIC.format(
                name=char.name, item=name, hp=gained))]
            + combat.advance(world, fight, now))


def equip(world: WorldState, node: str, char: Character, query: str,
          now: float) -> list[Reply]:
    """`equipar <objeto>`: wear a carried piece of equipment in its slot,
    replacing whatever was there (which stays in the inventory)."""
    catalog = world.campaign.shop.by_id() if world.campaign.shop else {}
    carried = list(dict.fromkeys(char.inventory))
    item_id = names.find(query, [(i, catalog[i].name if i in catalog else i)
                                 for i in carried])
    if item_id is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item = catalog.get(item_id)
    name = item.name if item else item_id
    if item is None or not item.slot:
        return [Reply("dm", node, vocab.EQUIP_NOT_EQUIPMENT.format(item=name))]
    if char.equipped.get(item.slot) == item_id:
        return [Reply("dm", node, vocab.EQUIP_ALREADY.format(item=name))]

    fight = world.combats.get(char.location)
    in_fight = fight is not None and node in fight.order
    if in_fight and fight.order[fight.current] != node:
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    old = world.equipped_item(char, item.slot)
    char.equipped[item.slot] = item_id
    prop = EQUIPMENT_SLOTS[item.slot]
    bonus = vocab.EQUIP_BONUS[prop].format(n=item.props.get(prop, 0))
    done = (vocab.EQUIP_DONE.format(item=name, bonus=bonus, old=old.name) if old
            else vocab.EQUIP_DONE_FIRST.format(item=name, bonus=bonus))
    if not in_fight:
        return [Reply("dm", node, done)]
    return ([Reply("channel", char.location, vocab.EQUIP_PUBLIC.format(
                name=char.name, item=name))]
            + combat.advance(world, fight, now))
