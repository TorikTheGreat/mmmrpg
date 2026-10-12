"""Hygiene warnings: content that loads but will probably go wrong in play —
a flag read that nothing raises, a typo after an engine namespace, a
message that won't fit one packet, text outside Latin-1, reserved marks.
Printed on every load (`python -m mmmrpg.engine`, the host at boot): a warning
you have to remember to ask for gets forgotten. Never an error — content
may legally aspire to what doesn't exist yet."""

from __future__ import annotations

from dataclasses import dataclass, field, fields, is_dataclass
from typing import TYPE_CHECKING

from .. import conditions, reserved_flags, vocab
from ..delivery import HEADER_RESERVE, PACKET_BUDGET
from ..interaction import LEAVE_CHOICE, option_label
from ..items import use_text
from ..model import Adventure
from ..quests import completion_text
from ..render import item_refs, shop_lines
from ..state import initial_stock

from .interactions import _all_interactions

if TYPE_CHECKING:
    from .content import Content


# --- Flag hygiene ------------------------------------------------------

@dataclass
class _CanFire:
    """What content can make true, gathered in one pass — the yardstick
    every condition read is measured against."""
    char_flags: set[str] = field(default_factory=lambda: {reserved_flags.DEBTOR})
    world_flags: set[str] = field(default_factory=set)
    adventure_flags: set[str] = field(default_factory=set)   # set_adventure_flags, anywhere
    given_channels: set[str] = field(default_factory=set)
    founded: set[str] = field(default_factory=set)
    # Flags the ENGINE raises at runtime (engine/reserved_flags.py: no content
    # sets them). Reads of these are the system working — but the id AFTER the
    # namespace must name something that can actually raise it, or the
    # typo'd read never fires, silently (the very thing this hunts).
    beatable: set[str] = field(default_factory=set)
    abandonable: set[str] = field(default_factory=set)
    noticers: set[str] = field(default_factory=set)
    items: set[str] = field(default_factory=set)
    factions: set[str] = field(default_factory=set)
    settlements: set[str] = field(default_factory=set)

    @property
    def milestones(self) -> list[str]:
        """Milestone flags any content grants (`milestone.<category>.<id>`,
        Marco's braided-progression convention)."""
        return [f for f in self.char_flags if f.startswith(reserved_flags.MILESTONE)]


def _what_can_fire(content: Content, interactions: list) -> _CanFire:
    known = _CanFire()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                known.char_flags.update(opt.set_flags)
                known.world_flags.update(opt.set_world_flags)
                known.adventure_flags.update(opt.set_adventure_flags)
                if opt.give_channel:
                    known.given_channels.add(opt.give_channel)
                if opt.found_settlement:
                    known.founded.add(opt.found_settlement)
    for q in content.quests.values():
        known.char_flags.update(q.complete.set_flags)
        known.world_flags.update(q.complete.set_world_flags)
        if q.complete.found_settlement:
            known.founded.add(q.complete.found_settlement)
    for a in content.adventures.values():
        for ch in a.chapters.values():
            known.world_flags.update(ch.set_world_flags)
        if a.on_abandon:
            known.char_flags.update(a.on_abandon.set_flags)
            known.world_flags.update(a.on_abandon.set_world_flags)
    for item in content.campaign.items.values():
        if item.use is not None:
            known.char_flags.update(item.use.set_flags)
            known.world_flags.update(item.use.set_world_flags)
            known.adventure_flags.update(item.use.set_adventure_flags)
    known.abandonable = set(content.adventures) | set(content.quests)
    known.beatable = {e.monster for a in content.adventures.values()
                      for ch in a.chapters.values() for e in ch.encounters}
    known.noticers = known.beatable | set(content.npcs)
    known.items = content.campaign.item_ids()
    known.factions = set(content.factions)
    known.settlements = set(content.campaign.settlements)
    return known


def content_warnings(content: Content) -> list[str]:
    """Suspicious-but-legal content: conditions that can never fire.

    The condition DSL treats an unknown condition as false BY DESIGN (so
    content may aspire to mechanics the engine lacks) — which makes a typo'd
    flag indistinguishable from an aspirational one: it never fires, silently.
    This is the countermeasure: WARN (never fail) about every `flag.*` /
    `world.*` read that no content can raise, every `has.*` no item satisfies,
    and every clear of a flag nothing sets. Unknown verbs stay silent — those
    are the aspirational mechanism working as intended.
    """
    campaign, adventures, quests = content.campaign, content.adventures, content.quests
    interactions = _all_interactions(content.npcs, content.origins, adventures)
    warnings = _length_warnings(content, interactions)
    warnings += _text_warnings(content)
    known = _what_can_fire(content, interactions)

    def check(where: str, conds: list[str]) -> None:
        for cond in conds:
            found = _condition_warning(where, cond, known)
            if found:
                warnings.append(found)

    for what, inter in interactions:
        for sid, st in inter.steps.items():
            for opt in st.options:
                check(f"{what} [steps.{sid}]", opt.conditions)
                warnings += _clear_warnings(f"{what} [steps.{sid}]", opt.clear_flags, known)
    for aid, a in adventures.items():
        check(f"adventure '{aid}' entry", a.entry)
        for cid, ch in a.chapters.items():
            for e in ch.encounters:
                for rule in e.stances:
                    check(f"adventure '{aid}' [chapters.{cid}] stance", rule.when)
        warnings += _edge_warnings(aid, a, known)
    for r in campaign.raids:
        for rule in r.stances:
            check(f"raid '{r.id}' stance", rule.when)
    for stid, st in campaign.settlements.items():
        if stid not in known.founded:
            warnings.append(f"[settlements.{stid}]: declared but nothing ever founds "
                            f"it — a prize nobody can win")
        check(f"[settlements.{stid}] found_when", st.found_when)
        check(f"[settlements.{stid}] keep", st.keep)
    # A secret channel named like a room is legal (the loader's radio-name
    # check refuses only real clashes) but invites pasting the wrong key.
    rooms = set(campaign.world.locations).union(*(a.locations for a in adventures.values()))
    for scid, sc in campaign.secret_channels.items():
        if scid not in known.given_channels:
            warnings.append(f"[secret_channels.{scid}]: declared but nothing ever "
                            f"gives it — a secret nobody can receive")
        if sc.name in rooms:
            warnings.append(f"[secret_channels.{scid}]: its radio name '{sc.name}' "
                            f"is also a room's channel name — players configure by "
                            f"typing names, and two channels named alike invite "
                            f"pasting the wrong key")
        check(f"[secret_channels.{scid}] keep", sc.keep)
    for qid, q in quests.items():
        check(f"quest '{qid}' start_when", q.start_when)
        for o in q.objectives:
            check(f"quest '{qid}' objective '{o.id}'", o.done_when)
        warnings += _clear_warnings(f"quest '{qid}' [complete]", q.complete.clear_flags, known)
    for iid, item in campaign.items.items():
        if item.use is not None:
            check(f"item '{iid}' [use]", item.use.conditions)
            warnings += _clear_warnings(f"item '{iid}' [use]", item.use.clear_flags, known)
    warnings += _item_warnings(content, interactions)
    return warnings


# --- Items, equipment and shops ------------------------------------------

def _item_warnings(content: Content, interactions: list) -> list[str]:
    """Items nothing hands out, slots nothing fills, shops whose room id is
    ambiguous, and trades that print gold."""
    campaign = content.campaign
    obtainable: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                obtainable.update(opt.give_items)
    for q in content.quests.values():
        obtainable.update(q.complete.give_items)
    for item in campaign.items.values():
        if item.use is not None:
            obtainable.update(item.use.give_items)
    for shop in campaign.shops.values():
        # An empty shelf (`stock = 0`) never sells: no source.
        obtainable.update(o.item for o in shop.sells if o.stock != 0)
    monsters = list(content.bestiary.values()) + [
        m for a in content.adventures.values() for m in a.monsters.values()]
    for m in monsters:
        obtainable.update(m.loot_items)
    warnings = [f"item '{iid}': nothing gives, sells or drops it — nobody can ever "
                f"carry it (only the GM)"
                for iid in sorted(set(campaign.items) - obtainable)]
    # `usar`, `comprar` and `vender` find an item by name as well as by id —
    # the first of two same-named items would always win.
    named: dict[str, str] = {}
    for iid, item in campaign.items.items():
        first = named.setdefault(item.name.casefold(), iid)
        if first != iid:
            warnings.append(f"item '{iid}': has the same name as item '{first}' "
                            f"(«{item.name}») — a player typing the name always gets "
                            f"'{first}'; rename one")
    used = {item.slot for item in campaign.items.values() if item.slot}
    warnings += [f"[equipment]: slot '{slot}' is declared but no item goes there"
                 for slot in campaign.equipment_slots if slot not in used]

    # Room ids are local to each bundle: a shop's room id that names rooms
    # in several places opens the shop in every one of them.
    places: dict[str, list[str]] = {}
    for loc in list(campaign.world.locations) + list(campaign.settlements):
        places.setdefault(loc, []).append("the world")
    for aid, a in content.adventures.items():
        for loc in a.locations:
            places.setdefault(loc, []).append(f"adventure '{aid}'")
    for sid, shop in campaign.shops.items():
        where = places.get(shop.location, [])
        if len(where) > 1:
            warnings.append(f"shop '{sid}': room '{shop.location}' exists in "
                            f"{' and '.join(where)} — the shop opens in all of them")

    # Selling for more than anyone sells it for is a money press.
    cheapest: dict[str, tuple[int, str]] = {}
    for sid, shop in campaign.shops.items():
        for o in shop.sells:
            if o.item not in cheapest or o.price < cheapest[o.item][0]:
                cheapest[o.item] = (o.price, sid)
    for sid, shop in campaign.shops.items():
        for o in shop.buys:
            if o.item in cheapest and o.price > cheapest[o.item][0]:
                price, seller = cheapest[o.item]
                warnings.append(f"shop '{sid}' buys '{o.item}' for {o.price} but shop "
                                f"'{seller}' sells it for {price} — buying and selling "
                                f"it again and again prints gold")
    return warnings


def _condition_warning(where: str, cond: str, known: _CanFire) -> str | None:
    """Why one condition read can never fire, or None when it can."""
    # A negated read must itself be able to fire, so `not.` is looked through.
    _, verb, arg = conditions.split(cond)
    if verb == "flag":
        return _flag_warning(where, cond, arg, known)
    if verb == "world" and arg not in known.world_flags:
        return (f"{where}: reads '{cond}' but nothing sets that "
                f"world flag — it can never fire (typo?)")
    if verb == "has" and arg not in known.items:
        return f"{where}: reads '{cond}' but no such item exists — it can never fire"
    if verb == "faction" and arg != conditions.NO_FACTION and arg not in known.factions:
        return (f"{where}: reads '{cond}' but no such faction is "
                f"registered — it can never fire (typo?)")
    if verb == "settlement" and arg not in known.settlements:
        return (f"{where}: reads '{cond}' but no such settlement is "
                f"declared — it can never fire (typo?)")
    if verb == reserved_flags.MILESTONES:
        return _milestone_warning(where, cond, arg, known)
    return None


def _flag_warning(where: str, cond: str, arg: str, known: _CanFire) -> str | None:
    """A character-flag read: a reserved engine namespace must name something
    that can raise it; any other flag must be set by some content."""
    engine_raised = ((reserved_flags.DEFEATED, known.beatable,
                      "no encounter places that creature"),
                     (reserved_flags.ABANDONED, known.abandonable,
                      "no adventure or quest has that id"),
                     (reserved_flags.SEEN_BY, known.noticers,
                      "no NPC or placed creature has that id"))
    for prefix, raisers, why in engine_raised:
        if arg.startswith(prefix):
            if arg[len(prefix):] in raisers:
                return None
            return f"{where}: reads '{cond}' but {why} — it can never fire (typo?)"
    if arg not in known.char_flags:
        return (f"{where}: reads '{cond}' but nothing sets that "
                f"character flag — it can never fire (typo?)")
    return None


def _milestone_warning(where: str, cond: str, arg: str, known: _CanFire) -> str | None:
    """`milestones.<category>.<n>`: well-formed, not vacuous, and some content
    grants a milestone of that category. Category matching mirrors the
    RUNTIME's prefix semantics — a flag `milestone.a.b.c` counts for both
    `milestones.a.N` and `milestones.a.b.N` — so a multi-segment category
    must not false-warn."""
    threshold = conditions.milestone_threshold(arg)
    if threshold is None:
        return (f"{where}: '{cond}' is malformed — the shape is "
                f"milestones.<category>.<n> (e.g. milestones.combat.3)")
    category, count = threshold
    if count == 0:
        return (f"{where}: '{cond}' is vacuously TRUE for everyone "
                f"(a threshold of 0) — dropped digit?")
    prefix = f"{reserved_flags.MILESTONE}{category}."
    if not any(f.startswith(prefix) for f in known.milestones):
        return (f"{where}: reads '{cond}' but nothing grants any "
                f"'{prefix}*' milestone — it can never fire")
    return None


def _clear_warnings(where: str, cleared: list[str], known: _CanFire) -> list[str]:
    """Clearing a flag nothing ever sets (engine-raised flags excepted)."""
    return [f"{where}: clears flag '{f}' but nothing ever sets it"
            for f in cleared
            if f not in known.char_flags and not f.startswith(reserved_flags.ENGINE_RAISED)]


def _edge_warnings(aid: str, a: Adventure, known: _CanFire) -> list[str]:
    """Chapter edges read the INSTANCE with `flag.*`, whose only setters are
    this same adventure's engine events (on_death / on_all_down) and whatever
    a conversation raises on it (`set_adventure_flags`: a bribed guard, a
    turned bandit) — plus `world.*`; any other verb can never fire there."""
    instance_flags = {a.on_all_down} if a.on_all_down else set()
    for ch in a.chapters.values():
        instance_flags.update(e.on_death for e in ch.encounters if e.on_death)
    instance_flags |= known.adventure_flags
    warnings = []
    for cid, ch in a.chapters.items():
        for edge in ch.paths:
            for c in edge.conditions:
                _, verb, arg = conditions.split(c)
                if verb == "flag" and arg not in instance_flags:
                    warnings.append(
                        f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                        f"no encounter/on_all_down of this adventure raises it")
                elif verb == "world" and arg not in known.world_flags:
                    warnings.append(
                        f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                        f"nothing sets that world flag")
                elif verb in conditions.VERBS and verb not in conditions.EDGE_VERBS:
                    warnings.append(
                        f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}', but "
                        f"edges only understand flag.* (instance) and world.* — "
                        f"it can never fire")
    return warnings


# --- Length and text hygiene ------------------------------------------

# What one room adds to a chapter's arrival news besides its id: the wording
# and the frequency name that carries it («, canal aventura1»), ~20 bytes.
ROOM_LINE_EXTRA_BYTES = 20


def _length_warnings(content: Content, interactions: list) -> list[str]:
    """Composed player-facing messages that won't fit the way they are sent.

    Delivery (engine/delivery.py) sends a dialogue step as the narrative (the
    NPC's introduction on the opening step, then the prompt) followed by the
    option list as ONE block that is never split. So the rules are: the
    option list MUST fit a packet (with room for a `[n/N]` number) — it can't
    be cut, and a player must see every option or none; a narrative that
    doesn't fit is merely split (worth shortening).

    The budget is one LoRa packet (delivery.PACKET_BUDGET): design for
    brevity, don't depend on fragmentation. The transport chunks longer
    texts rather than crash, but every extra packet is airtime and a fresh
    chance to be lost — a message the medium has to split is a message
    worth rewriting shorter."""
    def size(text: str) -> int:
        return len(text.encode("utf-8"))

    campaign = content.campaign
    options_budget = PACKET_BUDGET - HEADER_RESERVE
    intros = {f"npc '{nid}'": (n.dialogue.start, f"{n.name}: {n.description}"
                               if n.description else n.name)
              for nid, n in content.npcs.items()}
    catalog = campaign.items
    warnings = []
    for what, inter in interactions:
        for sid, st in inter.steps.items():
            options = "\n".join([f"{i}) {option_label(o)}" for i, o in enumerate(st.options, 1)]
                                 + [f"{LEAVE_CHOICE}) {vocab.OPTION_LEAVE}"])
            if size(options) > options_budget:
                warnings.append(f"{what} [steps.{sid}]: the option list is "
                                f"{size(options)} bytes; it is never split, so it "
                                f"must fit {options_budget} (shorten the options)")
            narrative = st.prompt
            start, intro = intros.get(what, (None, ""))
            if sid == start and intro:
                narrative = f"{intro}\n{st.prompt}"
            if size(narrative) > PACKET_BUDGET:
                warnings.append(f"{what} [steps.{sid}]: the narrative (intro+prompt) is "
                                f"{size(narrative)} bytes, over the "
                                f"~{PACKET_BUDGET}-byte packet; it will be split "
                                f"(worth shortening)")
            for o in st.options:
                if size(o.lore) > PACKET_BUDGET:
                    warnings.append(f"{what} [steps.{sid}]: a lore line is "
                                    f"{size(o.lore)} bytes, over the packet budget")
    for lid, loc in campaign.locations.items():
        if size(f"{loc.name}: {loc.description}") > PACKET_BUDGET:
            warnings.append(f"[locations.{lid}]: name+description exceed the "
                            f"packet budget")
    # A room's `mirar` adds its shop's listing (here at the opening stock):
    # the look is split between lines anyway, but a listing longer than one
    # packet reaches the player cut in two, wares on separate screens.
    for sid, shop in campaign.shops.items():
        listing = "\n".join(shop_lines(catalog, shop, initial_stock(shop)))
        if size(listing) > PACKET_BUDGET - HEADER_RESERVE:
            warnings.append(f"shop '{sid}' (room '{shop.location}'): the listing `mirar` "
                            f"shows there is {size(listing)} bytes, over one packet — "
                            f"shorten the item names or split the wares")
    if size(campaign.welcome) > PACKET_BUDGET:
        warnings.append("[campaign] welcome: exceeds the packet budget")
    for aid, a in content.adventures.items():
        for cid, ch in a.chapters.items():
            # The arrival news: the narration plus where each room is played.
            banner = ch.announce or f"{ch.title}: {ch.description}"
            where = sum(len(loc) + ROOM_LINE_EXTRA_BYTES for loc in ch.locations)
            if ch.locations and size(banner) + where > PACKET_BUDGET:
                warnings.append(f"adventure '{aid}' [chapters.{cid}]: the arrival news "
                                f"(announce + where each room is played) likely "
                                f"exceeds the packet budget")
    for qid, q in content.quests.items():
        first = q.objectives[0].description if q.objectives else ""
        composed = vocab.QUEST_STARTED.format(name=q.name, description=q.description,
                                              objective=first)
        if size(composed) > PACKET_BUDGET:
            warnings.append(f"quest '{qid}': the start message (name+description+"
                            f"first objective) exceeds the packet budget")
        # The completion DM (bench run 2026-09-24: the reward spilled into a
        # packet of its own, «[5/5] +25)»). A DM's budget leaves room for [n/N].
        items = item_refs(catalog, q.complete.give_items)
        if size(completion_text(q, items)) > PACKET_BUDGET - HEADER_RESERVE:
            warnings.append(f"quest '{qid}' [complete]: the completion message (lore + "
                            f"rewards) exceeds one packet — shorten the lore")
    full = campaign.character_start.max_hp
    for iid, item in catalog.items():
        if item.use is not None and size(use_text(catalog, item.name, item.use, hp=full,
                                                  max_hp=full)) > PACKET_BUDGET - HEADER_RESERVE:
            warnings.append(f"item '{iid}' [use]: what `usar` says (effects + lore + "
                            f"items) exceeds one packet — shorten the lore")
    return warnings


def _text_warnings(content: Content) -> list[str]:
    """Player-facing text outside Latin-1, or using the engine's own marks.

    The 2026-09-24 radio playtest: the T-Deck's font has no em dash (—) —
    Latin-1 (accents, ñ, «», ·) renders, the rest may not. The lowest common
    screen sets the rule, so every string any content carries is checked
    (ids included: they are shown too, as channel names and in `mirar`).
    Brackets and braces are the engine's signals — `[fin]`, system codes,
    `{quest}` — so content using them would read as the engine speaking."""
    found: dict[str, set[str]] = {}
    reserved: dict[str, set[str]] = {}

    def walk(value, path: str) -> None:
        if isinstance(value, str):
            bad = {c for c in value if ord(c) > 0xFF}
            if bad:
                found.setdefault(path, set()).update(bad)
            marks = {c for c in value if c in "[]{}"}
            if marks:
                reserved.setdefault(path, set()).update(marks)
        elif is_dataclass(value):
            for f in fields(value):
                walk(getattr(value, f.name), f"{path}.{f.name}")
        elif isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}[{k}]")
        elif isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")

    # Each part walked from its own root: a path reads «[borin].name».
    for part in (content.campaign, content.adventures, content.npcs, content.origins,
                 content.quests, content.factions):
        walk(part, "")
    return ([f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r}, outside "
             f"Latin-1 — some radios (the T-Deck) can't show it"
             for path, chars in sorted(found.items())]
            + [f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r} — [ ] and "
               f"{{ }} are the engine's signals (system codes, quests)"
               for path, chars in sorted(reserved.items())])
