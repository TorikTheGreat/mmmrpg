"""Buying, using and equipping items: `comprar`, `usar`, `equipar`.

What an item DOES is content: the shop entry declares its effect in `props`
(a `heal` amount, say). The engine only knows how to apply the effects it
supports, and says so plainly for the rest — buying a potion that did
nothing was the trust-breaker of the 2026-09-24 playtest.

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

from . import combat, names, vocab
from .model import EQUIPMENT_SLOTS, ShopItem
from .reply import Reply
from .state import Character, CombatState, WorldState


def buy(world: WorldState, node: str, char: Character, query: str) -> list[Reply]:
    """`comprar <objeto>`: pay for an item of the shop you stand in. Never
    on credit: what you can't pay (or what is sold out) is refused whole."""
    shop = world.campaign.shop
    if shop is None or char.location != shop.location:
        return [Reply("dm", node, vocab.BUY_NO_SHOP_HERE)]
    item_id = names.find(query, [(it.id, it.name) for it in shop.items])
    item = shop.by_id().get(item_id) if item_id else None
    if item is None:
        return [Reply("dm", node, vocab.BUY_NO_ITEM.format(item=query))]
    if item.stock is not None and world.shop_stock.get(item.id, 0) <= 0:
        return [Reply("dm", node, vocab.BUY_NO_STOCK.format(item=item.name))]
    if char.gold < item.price:
        return [Reply("dm", node, vocab.BUY_NO_GOLD.format(
            item=item.name, price=item.price, gold=char.gold))]

    char.gold -= item.price
    char.inventory.append(item.id)
    if item.stock is not None:
        world.shop_stock[item.id] -= 1
    bought = vocab.BUY_OK.format(item=item.name, price=item.price, gold=char.gold)
    if item.slot:           # equipment does nothing until worn: say how
        # The id, as the shop lists it «(espada_corta)»: one word to type
        # (playtest 2026-09-25 — the name works too, but the hint should show
        # the same form the player just used to buy).
        bought += " " + vocab.BUY_EQUIP_HINT.format(id=item.id)
    return [Reply("dm", node, bought)]


def use(world: WorldState, node: str, char: Character, query: str,
        now: float) -> list[Reply]:
    """`usar <objeto>`: apply a carried item's effect, spending it."""
    found = _carried(world, char, query)
    if found is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item_id, item, name = found
    if item and item.slot:
        return [Reply("dm", node, vocab.USE_IS_EQUIPMENT.format(item=name, id=item_id))]
    heal = int(item.props.get("heal", 0)) if item else 0
    if heal <= 0:
        return [Reply("dm", node, vocab.USE_NO_EFFECT.format(item=name))]
    if char.hp >= char.max_hp:
        return [Reply("dm", node, vocab.USE_ALREADY_FULL.format(item=name))]
    fight = combat.fight_of(world, node, char)
    if not _may_act(fight, node):
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    char.inventory.remove(item_id)
    before = char.hp
    char.hp = min(char.max_hp, char.hp + heal)
    gained = char.hp - before
    return _acted(world, fight, node, char, now,
                  private=vocab.USE_HEALED.format(item=name, hp=gained, now=char.hp,
                                                  max=char.max_hp),
                  public=vocab.USE_HEALED_PUBLIC.format(name=char.name, item=name,
                                                        hp=gained))


def equip(world: WorldState, node: str, char: Character, query: str,
          now: float) -> list[Reply]:
    """`equipar <objeto>`: wear a carried piece of equipment in its slot,
    replacing whatever was there (which stays in the inventory)."""
    found = _carried(world, char, query)
    if found is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item_id, item, name = found
    if item is None or not item.slot:
        return [Reply("dm", node, vocab.EQUIP_NOT_EQUIPMENT.format(item=name))]
    if char.equipped.get(item.slot) == item_id:
        return [Reply("dm", node, vocab.EQUIP_ALREADY.format(item=name))]
    fight = combat.fight_of(world, node, char)
    if not _may_act(fight, node):
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    old = world.equipped_item(char, item.slot)
    char.equipped[item.slot] = item_id
    prop = EQUIPMENT_SLOTS[item.slot]
    bonus = vocab.EQUIP_BONUS[prop].format(n=item.props.get(prop, 0))
    done = (vocab.EQUIP_DONE.format(item=name, bonus=bonus, old=old.name) if old
            else vocab.EQUIP_DONE_FIRST.format(item=name, bonus=bonus))
    return _acted(world, fight, node, char, now, private=done,
                  public=vocab.EQUIP_PUBLIC.format(name=char.name, item=name))


def _carried(world: WorldState, char: Character,
             query: str) -> tuple[str, ShopItem | None, str] | None:
    """The carried item `query` names, as (id, catalog entry, name to show) —
    or None when they carry nothing by that name. An id the catalog doesn't
    know still resolves (shown by its id)."""
    catalog = world.campaign.item_catalog()
    carried = list(dict.fromkeys(char.inventory))          # distinct, in order
    item_id = names.find(query, [(i, catalog[i].name if i in catalog else i)
                                 for i in carried])
    if item_id is None:
        return None
    item = catalog.get(item_id)
    return item_id, item, item.name if item else item_id


def _may_act(fight: CombatState | None, node: str) -> bool:
    """Out of a fight (`fight` None), always; in one, only on your own turn."""
    return fight is None or fight.order[fight.current] == node


def _acted(world: WorldState, fight: CombatState | None, node: str, char: Character,
           now: float, *, private: str, public: str) -> list[Reply]:
    """How an item action is told: out of a fight, privately; in one, the
    room sees it — and the turn passes."""
    if fight is None:
        return [Reply("dm", node, private)]
    return [Reply("channel", char.location, public)] + combat.advance(world, fight, now)
