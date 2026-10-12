"""Trading, using and equipping items: `comprar`, `vender`, `usar`, `equipar`.

What an item DOES is content: its registry entry (`items/*.toml`) declares
a `use` block — the option vocabulary — or a `slot` and a `bonus`. The
engine only applies them, and says so plainly when an item does nothing —
buying a potion that did nothing was the trust-breaker of the 2026-09-24
playtest.

Shops trade where they stand: `comprar` and `vender` act on the shop of the
room you are in, and only on what it sells or buys.

In a fight, using an item IS your action: only on your turn, and it spends
the turn (Marco's call: "¿curo o pego?" must be a real decision). Outside a
fight it is free and private. Equipment is the other kind (Marco,
2026-09-24): an item with a `slot` is not used but WORN — `equipar` puts it
on, one per slot, and while on, its bonus counts in every read of those
stats (`WorldState.stat_of`). Putting it on follows the same rule as a
potion: in a fight, on your turn, and it spends the turn.
"""

from __future__ import annotations

from . import combat, grants, names, render, vocab
from .model import HP, InteractionOption, Item
from .reply import Reply
from .state import (
    Character, CombatState, WorldState, missing_items, remove_items, roll_effects,
)


def buy(world: WorldState, node: str, char: Character, query: str) -> list[Reply]:
    """`comprar <objeto>`: pay for an item the shop you stand in sells.
    Never on credit: what you can't pay (or what is sold out) is refused
    whole."""
    shop = world.shop_here(char)
    if shop is None:
        return [Reply("dm", node, vocab.BUY_NO_SHOP_HERE)]
    if not shop.sells:
        return [Reply("dm", node, vocab.BUY_NOTHING_SOLD)]
    catalog = world.campaign.items
    item_id = names.find(query, [(o.item, catalog[o.item].name) for o in shop.sells])
    offer = shop.selling().get(item_id) if item_id else None
    if offer is None:
        return [Reply("dm", node, vocab.BUY_NO_ITEM.format(item=query))]
    item = catalog[offer.item]
    stock = world.shop_stock.get(shop.id, {})
    if offer.stock is not None and stock.get(item.id, 0) <= 0:
        return [Reply("dm", node, vocab.BUY_NO_STOCK.format(item=item.name))]
    if char.gold < offer.price:
        return [Reply("dm", node, vocab.BUY_NO_GOLD.format(
            item=item.name, price=offer.price, gold=char.gold))]

    char.gold -= offer.price
    char.inventory.append(item.id)
    if offer.stock is not None:
        stock[item.id] -= 1            # it was > 0 above: the shelf is on file
    bought = vocab.BUY_OK.format(item=item.name, price=offer.price, gold=char.gold)
    if item.slot:           # equipment does nothing until worn: say how
        # The id, as the shop lists it «(espada_corta)»: one word to type
        # (playtest 2026-09-25 — the name works too, but the hint should show
        # the same form the player just used to buy).
        bought += " " + vocab.BUY_EQUIP_HINT.format(id=item.id)
    return [Reply("dm", node, bought)]


def sell(world: WorldState, node: str, char: Character, query: str) -> list[Reply]:
    """`vender <objeto>`: the shop you stand in pays its price for one copy
    of a carried item it buys. Selling the last copy of what you have on
    takes it off (said in the reply) — the same rule as being robbed of it
    or trading it away (`state.remove_items`). A shop that also sells the
    item with a limited stock puts it back on the shelf."""
    shop = world.shop_here(char)
    if shop is None:
        return [Reply("dm", node, vocab.BUY_NO_SHOP_HERE)]
    found = _carried(world, char, query)
    if found is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item_id, _, name = found
    offer = shop.buying().get(item_id)
    if offer is None:
        return [Reply("dm", node, vocab.SELL_NOT_WANTED.format(item=name))]

    taken_off = remove_items(char, [item_id])
    char.gold += offer.price
    resold = shop.selling().get(item_id)
    if resold is not None and resold.stock is not None:
        stock = world.shop_stock.setdefault(shop.id, {})
        stock[item_id] = stock.get(item_id, 0) + 1
    said = vocab.SELL_OK_WORN if taken_off else vocab.SELL_OK
    return [Reply("dm", node, said.format(item=name, price=offer.price, gold=char.gold))]


def use(world: WorldState, node: str, char: Character, query: str,
        now: float) -> list[Reply]:
    """`usar <objeto>`: apply a carried item's `use` block, spending the
    item unless it says `consumed = false`.

    Refused whole — nothing spent — when the block's conditions don't hold,
    when its gold cost or the items it takes aren't all there (the dialogue
    rule: no transaction takes more than you have), or when all it would do
    is heal someone already at full health."""
    found = _carried(world, char, query)
    if found is None:
        return [Reply("dm", node, vocab.USE_NOT_CARRIED.format(item=query))]
    item_id, item, name = found
    if item is not None and item.slot:
        return [Reply("dm", node, vocab.USE_IS_EQUIPMENT.format(item=name, id=item_id))]
    if item is None or item.use is None:
        return [Reply("dm", node, vocab.USE_NO_EFFECT.format(item=name))]
    block = item.use
    if not all(world.condition_met(char, c) for c in block.conditions):
        return [Reply("dm", node, vocab.USE_REFUSED.format(item=name))]
    if _only_heals(block) and char.hp >= char.max_hp:
        return [Reply("dm", node, vocab.USE_ALREADY_FULL.format(item=name))]
    fight = combat.fight_of(world, node, char)
    if not _may_act(fight, node):
        return [Reply("dm", node, vocab.NOT_YOUR_TURN)]

    # The item itself is spent first: a use that also "takes" one more of
    # the same needs a second copy.
    pack = list(char.inventory)
    if item.consumed:
        pack.remove(item_id)
    missing = missing_items(pack, block.take_items)
    if missing:
        return [Reply("dm", node, render.missing_items_text(world.campaign.items, missing))]
    # Rolled from the effects stream every option draws from, so a session
    # stays reproducible from the world seed.
    rolled = roll_effects(block.effects, world.dialogue_rng()) if block.effects else {}
    if char.gold + rolled.get("gold", 0) < 0:
        return [Reply("dm", node, vocab.CANT_AFFORD.format(
            cost=-rolled["gold"], gold=char.gold))]

    if item.consumed:
        remove_items(char, [item_id])
    # Only an item used mid-fight may kill with its `hp`: outside one, a use
    # wounds to 1 at worst (engine/grants.py).
    _, taken_off = grants.apply(world, char, block, rolled=rolled, lethal=fight is not None)
    private = use_text(world.campaign.items, name, block, hp=char.hp, max_hp=char.max_hp)
    if taken_off:
        private += "  " + vocab.TAKEN_OFF.format(
            items=", ".join(render.item_refs(world.campaign.items, taken_off)))
    # The room witnesses the line content chose.
    announced = ([Reply("channel", char.location, block.announce)]
                 if block.announce and char.location else [])
    if fight is None:
        return [Reply("dm", node, private)] + announced
    # In a fight the room sees the use and the turn passes — but what it
    # said and gave is still yours alone, as out of one.
    replies = [Reply("channel", char.location, vocab.USE_PUBLIC.format(
        name=char.name, item=name, effects=_effects_note(block)))]
    replies += announced + [Reply("dm", node, private)]
    if not char.alive:
        # Killed by what they used: told like a creature's kill, and the
        # fight goes on (or ends) as after any other death.
        replies += [Reply("channel", char.location, vocab.PLAYER_DOWN.format(name=char.name)),
                    Reply("dm", node, vocab.YOU_ARE_DEAD)]
    return replies + combat.advance(world, fight, now)


def use_text(catalog: dict[str, Item], name: str, block: InteractionOption, *,
             hp: int, max_hp: int) -> str:
    """The private account of a use: what it did, what it said, what it
    gave and took — and where your health stands when it touched it.
    Shared with the loader's length check, so the estimate is what is
    actually sent."""
    parts = [vocab.USE_DONE.format(item=name, effects=_effects_note(block))]
    if block.lore:
        parts.append(block.lore)
    # Handed over, then received: the order a dialogue tells a trade in.
    if block.take_items:
        parts.append(vocab.GAVE.format(
            items=", ".join(render.item_refs(catalog, block.take_items))))
    if block.give_items:
        parts.append(vocab.RECEIVED.format(
            items=", ".join(render.item_refs(catalog, block.give_items))))
    if HP in block.effects:
        parts.append(vocab.USE_HP_NOW.format(hp=hp, max=max_hp))
    return "  ".join(parts)


def _effects_note(block: InteractionOption) -> str:
    """« (PV +6)» — the effects as declared, or nothing."""
    return f" ({render.format_effects(block.effects)})" if block.effects else ""


def _only_heals(block: InteractionOption) -> bool:
    """Whether all a use does is restore hp — the one case where using it
    at full health would only waste it. Its `lore` and `announce` are
    flavour, not consequences: words alone don't make it worth spending."""
    expr = block.effects.get(HP, "")
    consequences = (block.set_flags, block.clear_flags, block.set_world_flags,
                    block.set_adventure_flags, block.give_items, block.take_items)
    return (set(block.effects) == {HP} and not expr.strip().startswith("-")
            and not any(consequences))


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
    bonus = f" ({render.format_bonus(item.bonus)})" if item.bonus else ""
    done = (vocab.EQUIP_DONE.format(item=name, bonus=bonus, old=old.name) if old
            else vocab.EQUIP_DONE_FIRST.format(item=name, bonus=bonus))
    return _acted(world, fight, node, char, now, private=done,
                  public=vocab.EQUIP_PUBLIC.format(name=char.name, item=name))


def _carried(world: WorldState, char: Character,
             query: str) -> tuple[str, Item | None, str] | None:
    """The carried item `query` names, as (id, registry entry, name to show)
    — or None when they carry nothing by that name. An id the registry
    doesn't know still resolves (shown by its id)."""
    catalog = world.campaign.items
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
    """How putting equipment on is told: out of a fight, privately; in one,
    the room sees it — and the turn passes. (`usar` tells its own way: what
    a use said and gave stays private in a fight too.)"""
    if fight is None:
        return [Reply("dm", node, private)]
    return [Reply("channel", char.location, public)] + combat.advance(world, fight, now)
