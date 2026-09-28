"""Hygiene warnings: content that loads but will probably go wrong in play —
a flag read that nothing raises, a typo after an engine namespace, a
message that won't fit one packet, text outside Latin-1, reserved marks.
Printed on every load (`python -m engine`, the host at boot): a warning
you have to remember to ask for gets forgotten."""

from __future__ import annotations

from dataclasses import fields, is_dataclass

from ..delivery import HEADER_RESERVE, PACKET_BUDGET
from .. import conditions, reserved_flags, vocab
from ..interaction import LEAVE_CHOICE, option_label
from ..quests import completion_text
from ..render import item_refs
from ..model import Adventure, Campaign, Faction, Npc, Origin, Quest

from .interactions import _all_interactions


# --- Flag hygiene ------------------------------------------------------


def content_warnings(campaign: Campaign, adventures: dict[str, Adventure],
                     npcs: dict[str, Npc] | None = None,
                     origins: dict[str, Origin] | None = None,
                     quests: dict[str, Quest] | None = None,
                     factions: dict[str, Faction] | None = None) -> list[str]:
    """Suspicious-but-legal content: conditions that can never fire.

    The condition DSL treats an unknown condition as false BY DESIGN (so
    content may aspire to mechanics the engine lacks) — which makes a typo'd
    flag indistinguishable from an aspirational one: it never fires, silently.
    This is the countermeasure: WARN (never fail) about every `flag.*` /
    `world.*` read that no content can raise, every `has.*` no item satisfies,
    and every clear of a flag nothing sets. Unknown verbs (`faction.*`) stay
    silent — those are the aspirational mechanism working as intended.
    """
    npcs, origins, quests = npcs or {}, origins or {}, quests or {}
    factions = factions or {}
    interactions = _all_interactions(npcs, origins, adventures)
    warnings = _length_warnings(campaign, interactions, quests, npcs, adventures)
    warnings += _charset_warnings(campaign, adventures, npcs, origins, quests, factions)

    # Every flag content can raise, by scope.
    char_flags: set[str] = {reserved_flags.DEBTOR}     # the engine raises this one
    world_flags: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                char_flags.update(opt.set_flags)
                world_flags.update(opt.set_world_flags)
    for q in quests.values():
        char_flags.update(q.complete.set_flags)
        world_flags.update(q.complete.set_world_flags)
    for a in adventures.values():
        for ch in a.chapters.values():
            world_flags.update(ch.set_world_flags)
        if a.on_abandon:
            char_flags.update(a.on_abandon.set_flags)
            world_flags.update(a.on_abandon.set_world_flags)

    #  Milestone flags any content grants (`milestone.<category>.<id>`,
    #  Marco's braided-progression convention). Category matching mirrors the
    #  RUNTIME's prefix semantics — a flag `milestone.a.b.c` counts for both
    #  `milestones.a.N` and `milestones.a.b.N` — so hygiene must test prefixes
    #  too, not first-segment equality (a multi-segment category would
    #  false-warn).
    granted_milestones = [f for f in char_flags if f.startswith(reserved_flags.MILESTONE)]
    #  Flags the ENGINE raises at runtime (engine/reserved_flags.py: no content sets
    #  them). Reads of these are the system working — but the id AFTER the
    #  namespace must name something that can actually raise it, or the
    #  typo'd read never fires, silently (the very thing this hunts).
    abandonable = set(adventures) | set(quests)
    beatable = {e.monster for a in adventures.values()
                for ch in a.chapters.values() for e in ch.encounters}
    noticers = beatable | set(npcs)

    def check(where: str, cond: str) -> None:
        # A negated read must itself be able to fire, so `not.` is looked through.
        _, verb, arg = conditions.split(cond)
        if verb == "flag":
            if arg.startswith(reserved_flags.DEFEATED):
                if arg[len(reserved_flags.DEFEATED):] not in beatable:
                    warnings.append(f"{where}: reads '{cond}' but no encounter "
                                    f"places that creature — it can never fire (typo?)")
            elif arg.startswith(reserved_flags.ABANDONED):
                if arg[len(reserved_flags.ABANDONED):] not in abandonable:
                    warnings.append(f"{where}: reads '{cond}' but no adventure or quest "
                                    f"has that id — it can never fire (typo?)")
            elif arg.startswith(reserved_flags.SEEN_BY):
                if arg[len(reserved_flags.SEEN_BY):] not in noticers:
                    warnings.append(f"{where}: reads '{cond}' but no NPC or placed "
                                    f"creature has that id — it can never fire (typo?)")
            elif arg not in char_flags:
                warnings.append(f"{where}: reads '{cond}' but nothing sets that "
                                f"character flag — it can never fire (typo?)")
        elif verb == "world" and arg not in world_flags:
            warnings.append(f"{where}: reads '{cond}' but nothing sets that "
                            f"world flag — it can never fire (typo?)")
        elif verb == "has" and arg not in campaign.item_ids():
            warnings.append(f"{where}: reads '{cond}' but no such item exists "
                            f"— it can never fire")
        elif verb == "faction" and arg != conditions.NO_FACTION and arg not in factions:
            warnings.append(f"{where}: reads '{cond}' but no such faction is "
                            f"registered — it can never fire (typo?)")
        elif verb == "settlement" and arg not in campaign.settlements:
            warnings.append(f"{where}: reads '{cond}' but no such settlement is "
                            f"declared — it can never fire (typo?)")
        elif verb == reserved_flags.MILESTONES:
            threshold = conditions.milestone_threshold(arg)
            category = threshold[0] if threshold else ""
            if threshold is None:
                warnings.append(f"{where}: '{cond}' is malformed — the shape is "
                                f"milestones.<category>.<n> (e.g. milestones.combat.3)")
            elif threshold[1] == 0:
                warnings.append(f"{where}: '{cond}' is vacuously TRUE for everyone "
                                f"(a threshold of 0) — dropped digit?")
            elif not any(f.startswith(f"{reserved_flags.MILESTONE}{category}.")
                         for f in granted_milestones):
                warnings.append(f"{where}: reads '{cond}' but nothing grants any "
                                f"'{reserved_flags.MILESTONE}{category}.*' milestone — it can never fire")

    for what, inter in interactions:
        for sid, st in inter.steps.items():
            for opt in st.options:
                for c in opt.conditions:
                    check(f"{what} [steps.{sid}]", c)
                for f in opt.clear_flags:
                    if f not in char_flags and not f.startswith(reserved_flags.ENGINE_RAISED):
                        warnings.append(f"{what} [steps.{sid}]: clears flag '{f}' "
                                        f"but nothing ever sets it")
    for aid, a in adventures.items():
        for c in a.entry:
            check(f"adventure '{aid}' entry", c)
        for cid, ch in a.chapters.items():
            for e in ch.encounters:
                for rule in e.stances:
                    for c in rule.when:
                        check(f"adventure '{aid}' [chapters.{cid}] stance", c)
        # Edge `flag.*` conditions read the INSTANCE, whose only setters are
        # this same adventure's engine events (on_death / on_all_down).
        instance_flags = {a.on_all_down} if a.on_all_down else set()
        for ch in a.chapters.values():
            instance_flags.update(e.on_death for e in ch.encounters if e.on_death)
        # ...and whatever a conversation raises on the instance (a bribed
        # guard, a turned bandit): `set_adventure_flags` anywhere in content.
        for _, inter in _all_interactions(npcs, origins, adventures):
            for st in inter.steps.values():
                for o in st.options:
                    instance_flags.update(o.set_adventure_flags)
        for cid, ch in a.chapters.items():
            for edge in ch.paths:
                for c in edge.conditions:
                    _, verb, arg = conditions.split(c)
                    if verb == "flag" and arg not in instance_flags:
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                            f"no encounter/on_all_down of this adventure raises it")
                    elif verb == "world" and arg not in world_flags:
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}' but "
                            f"nothing sets that world flag")
                    elif verb in conditions.VERBS and verb not in conditions.EDGE_VERBS:
                        warnings.append(
                            f"adventure '{aid}' [chapters.{cid}]: edge reads '{c}', but "
                            f"edges only understand flag.* (instance) and world.* — "
                            f"it can never fire")
    for r in campaign.raids:
        for rule in r.stances:
            for c in rule.when:
                check(f"raid '{r.id}' stance", c)

    given: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                if opt.give_channel:
                    given.add(opt.give_channel)
    founders: set[str] = set()
    for _, inter in interactions:
        for st in inter.steps.values():
            for opt in st.options:
                if opt.found_settlement:
                    founders.add(opt.found_settlement)
    for q in quests.values():
        if q.complete.found_settlement:
            founders.add(q.complete.found_settlement)
    for stid, st in campaign.settlements.items():
        if stid not in founders:
            warnings.append(f"[settlements.{stid}]: declared but nothing ever founds "
                            f"it — a prize nobody can win")
        for c in st.found_when:
            check(f"[settlements.{stid}] found_when", c)
        for c in st.keep:
            check(f"[settlements.{stid}] keep", c)

    room_names = set(campaign.world.locations)
    for a in adventures.values():
        room_names |= set(a.locations)
    for scid, sc in campaign.secret_channels.items():
        if scid not in given:
            warnings.append(f"[secret_channels.{scid}]: declared but nothing ever "
                            f"gives it — a secret nobody can receive")
        if sc.name in room_names:
            warnings.append(f"[secret_channels.{scid}]: its radio name '{sc.name}' "
                            f"is also a room's channel name — players configure by "
                            f"typing names, and two channels named alike invite "
                            f"pasting the wrong key")
        for c in sc.keep:
            check(f"[secret_channels.{scid}] keep", c)

    for qid, q in quests.items():
        for c in q.start_when:
            check(f"quest '{qid}' start_when", c)
        for o in q.objectives:
            for c in o.done_when:
                check(f"quest '{qid}' objective '{o.id}'", c)
        for f in q.complete.clear_flags:
            if f not in char_flags and not f.startswith(reserved_flags.ENGINE_RAISED):
                warnings.append(f"quest '{qid}' [complete]: clears flag '{f}' "
                                f"but nothing ever sets it")
    return warnings


# What fits in one LoRa packet, roughly (DESIGN §3: design for brevity, don't
# depend on fragmentation). The transport chunks longer texts rather than
# crash, but every extra packet is airtime and a fresh chance to be lost —
# a message the medium has to split is a message worth rewriting shorter.
MESSAGE_BYTES_BUDGET = PACKET_BUDGET


def _length_warnings(campaign: Campaign, interactions, quests: dict[str, Quest],
                     npcs: dict[str, Npc], adventures: dict) -> list[str]:
    """Composed player-facing messages that won't fit the way they are sent.

    Delivery (engine/delivery.py) sends a dialogue step as the narrative (the
    NPC's introduction on the opening step, then the prompt) followed by the
    option list as ONE block that is never split. So the rules are: the
    option list MUST fit a packet (with room for a `[n/N]` number) — it can't
    be cut, and a player must see every option or none; a narrative that
    doesn't fit is merely split (worth shortening)."""
    def size(text: str) -> int:
        return len(text.encode("utf-8"))

    options_budget = MESSAGE_BYTES_BUDGET - HEADER_RESERVE
    intros = {f"npc '{nid}'": (n.dialogue.start, f"{n.name}: {n.description}"
                               if n.description else n.name)
              for nid, n in npcs.items()}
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
            if size(narrative) > MESSAGE_BYTES_BUDGET:
                warnings.append(f"{what} [steps.{sid}]: the narrative (intro+prompt) is "
                                f"{size(narrative)} bytes, over the "
                                f"~{MESSAGE_BYTES_BUDGET}-byte packet; it will be split "
                                f"(worth shortening)")
            for o in st.options:
                if size(o.lore) > MESSAGE_BYTES_BUDGET:
                    warnings.append(f"{what} [steps.{sid}]: a lore line is "
                                    f"{size(o.lore)} bytes, over the packet budget")
    for lid, loc in campaign.locations.items():
        if size(f"{loc.name}: {loc.description}") > MESSAGE_BYTES_BUDGET:
            warnings.append(f"[locations.{lid}]: name+description exceed the "
                            f"packet budget")
    if size(campaign.welcome) > MESSAGE_BYTES_BUDGET:
        warnings.append("[campaign] welcome: exceeds the packet budget")
    for aid, a in adventures.items():
        for cid, ch in a.chapters.items():
            # The arrival news: the narration plus where each room is played
            # (a frequency name per room, ~30 bytes each).
            banner = ch.announce or f"{ch.title}: {ch.description}"
            where = sum(len(loc) + 20 for loc in ch.locations)
            if ch.locations and size(banner) + where > MESSAGE_BYTES_BUDGET:
                warnings.append(f"adventure '{aid}' [chapters.{cid}]: the arrival news "
                                f"(announce + where each room is played) likely "
                                f"exceeds the packet budget")
    for qid, q in quests.items():
        first = q.objectives[0].description if q.objectives else ""
        composed = vocab.QUEST_STARTED.format(name=q.name, description=q.description,
                                              objective=first)
        if size(composed) > MESSAGE_BYTES_BUDGET:
            warnings.append(f"quest '{qid}': the start message (name+description+"
                            f"first objective) exceeds the packet budget")
        # The completion DM (bench run 2026-09-24: the reward spilled into a
        # packet of its own, «[5/5] +25)»). A DM's budget leaves room for [n/N].
        catalog = campaign.shop.by_id() if campaign.shop else {}
        items = item_refs(catalog, q.complete.give_items)
        if size(completion_text(q, items)) > MESSAGE_BYTES_BUDGET - HEADER_RESERVE:
            warnings.append(f"quest '{qid}' [complete]: the completion message (lore + "
                            f"rewards) exceeds one packet — shorten the lore")
    return warnings


def _charset_warnings(*content) -> list[str]:
    """Player-facing text outside Latin-1.

    The 2026-09-24 radio playtest: the T-Deck's font has no em dash (—) —
    Latin-1 (accents, ñ, «», ·) renders, the rest may not. The lowest common
    screen sets the rule, so every string any content carries is checked
    (ids included: they are shown too, as channel names and in `mirar`)."""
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

    for i, root in enumerate(content):
        walk(root, "")
    return ([f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r}, outside "
             f"Latin-1 — some radios (the T-Deck) can't show it"
             for path, chars in sorted(found.items())]
            + [f"text at {path.lstrip('.')} uses {''.join(sorted(chars))!r} — [ ] and "
               f"{{ }} are the engine's signals (system codes, quests)"
               for path, chars in sorted(reserved.items())])
