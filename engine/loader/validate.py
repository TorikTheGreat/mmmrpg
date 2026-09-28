"""Cross-file checks: what no single file can know (a placement names a real
NPC, an ending a real adventure and room, a reward a real item or
settlement, radio names are unique across everything)."""

from __future__ import annotations

from ..errors import ContentError
from ..model import (
    ADVENTURE_FREQUENCIES, Adventure, Campaign, Faction, Interaction, Npc, Origin, Quest,
)

from .interactions import _all_interactions


def validate_content(campaign: Campaign, adventures: dict[str, Adventure],
                     npcs: dict[str, Npc] | None = None,
                     origins: dict[str, Origin] | None = None,
                     quests: dict[str, Quest] | None = None,
                     factions: dict[str, Faction] | None = None) -> None:
    """Cross-bundle checks that need several halves of the content at once.

    An adventure is loaded on its own (it is a portable bundle), so it cannot
    know the world's rooms; NPCs and origins likewise cannot know which
    adventures exist. Everything that references *across* bundles is checked
    here: `return_to` names a world room, a placement names a real NPC, an
    interaction ending (`enter`/`at`/`prologue`) names a real adventure/room,
    a `give_quest` names a real quest, and a quest's rewards exist.
    """
    npcs = npcs or {}
    quests = quests or {}
    factions = factions or {}
    # Walking out of an adventure or a quest leaves the same engine flag,
    # `abandoned.<id>`: sharing an id would make one read as the other (a
    # quest would stop auto-starting because its namesake adventure was left).
    for shared in sorted(set(adventures) & set(quests)):
        raise ContentError(f"quest '{shared}' and adventure '{shared}' share an id — "
                           f"`abandoned.{shared}` would mean both; rename one")
    for aid, a in adventures.items():
        for cid, ch in a.chapters.items():
            if ch.return_to and ch.return_to not in campaign.world.locations:
                raise ContentError(
                    f"adventure '{aid}' [chapters.{cid}]: return_to '{ch.return_to}' is not one "
                    f"of the world's rooms {sorted(campaign.world.locations)}")
            for p in ch.npcs:
                if p.npc not in npcs:
                    raise ContentError(
                        f"adventure '{aid}' [chapters.{cid}]: places unknown npc '{p.npc}'")
            for e in ch.encounters:
                for fid in e.factions:
                    if fid not in factions:
                        raise ContentError(
                            f"adventure '{aid}' [chapters.{cid}]: encounter "
                            f"'{e.monster}' has a stance for unknown faction '{fid}'")
    for p in campaign.npcs:
        if p.npc not in npcs:
            raise ContentError(f"campaign [[npcs]]: unknown npc '{p.npc}'")
    for r in campaign.raids:
        for fid in r.factions:
            if fid not in factions:
                raise ContentError(f"raid '{r.id}': has a stance for unknown "
                                   f"faction '{fid}'")

    # Every radio name must be unique: two channels sharing a name (with
    # different keys) look identical in the stock app, and the wrong key WILL
    # get pasted.
    taken = {loc: "world room" for loc in campaign.world.locations}
    taken.update({st: "settlement" for st in campaign.settlements})
    taken.update({sc.name: "secret channel" for sc in campaign.secret_channels.values()})
    for i in range(ADVENTURE_FREQUENCIES):
        freq = campaign.frequency(i)
        if freq in taken:
            raise ContentError(
                f"campaign: adventure frequency '{freq}' clashes with {taken[freq]} "
                f"'{freq}' — choose another `adventure_channel`")
        taken[freq] = "the campaign's adventure frequency"
    for aid, a in sorted(adventures.items()):
        for freq in a.channels:
            if freq in taken:
                raise ContentError(
                    f"adventure '{aid}': frequency '{freq}' clashes with {taken[freq]} "
                    f"'{freq}'")
            taken[freq] = f"adventure '{aid}'"

    keyed = set(campaign.secret_channels) | set(campaign.settlements)
    known_rooms = (set(campaign.world.locations) | set(campaign.settlements)
                   | {loc for a in adventures.values() for loc in a.locations})
    interactions = _all_interactions(npcs, origins or {}, adventures)
    for what, inter in interactions:
        _validate_endings(what, inter, campaign, adventures)
        for sid, st in inter.steps.items():
            for opt in st.options:
                if opt.give_quest and opt.give_quest not in quests:
                    raise ContentError(
                        f"{what} [steps.{sid}]: gives unknown quest '{opt.give_quest}' "
                        f"(available: {sorted(quests)})")
                if opt.join_faction and opt.join_faction not in factions:
                    raise ContentError(
                        f"{what} [steps.{sid}]: joins unknown faction "
                        f"'{opt.join_faction}' (available: {sorted(factions)})")
                for ch_ref in (opt.give_channel, opt.rotate_channel):
                    if ch_ref and ch_ref not in keyed:
                        raise ContentError(
                            f"{what} [steps.{sid}]: references unknown keyed channel "
                            f"'{ch_ref}' (available: {sorted(keyed)})")
                if opt.move_to and opt.next is not None:
                    raise ContentError(
                        f"{what} [steps.{sid}]: option has `move_to` and `next` — "
                        f"a conversation can't follow you to another room; "
                        f"move on an ending")
                if opt.move_to and opt.move_to not in known_rooms:
                    raise ContentError(
                        f"{what} [steps.{sid}]: moves to unknown room '{opt.move_to}'")
                if opt.found_settlement and opt.found_settlement not in campaign.settlements:
                    raise ContentError(
                        f"{what} [steps.{sid}]: founds unknown settlement "
                        f"'{opt.found_settlement}' (available: {sorted(campaign.settlements)})")

    for qid, quest in quests.items():
        for item in quest.complete.give_items:
            if item not in campaign.item_ids():
                raise ContentError(
                    f"quest '{qid}' [complete]: gives unknown item '{item}' "
                    f"(known: {sorted(campaign.item_ids())})")
        target = quest.complete.found_settlement
        if target and target not in campaign.settlements:
            raise ContentError(f"quest '{qid}' [complete]: founds unknown settlement "
                               f"'{target}' (available: {sorted(campaign.settlements)})")
    for stid, st in campaign.settlements.items():
        if st.faction not in factions:
            raise ContentError(f"[settlements.{stid}]: belongs to unknown faction "
                               f"'{st.faction}' (available: {sorted(factions)})")
        for a in adventures.values():
            if stid in a.locations:
                raise ContentError(f"[settlements.{stid}]: its id collides with a room "
                                   f"of adventure '{a.id}'")


def _validate_endings(what: str, inter: Interaction, campaign: Campaign,
                      adventures: dict[str, Adventure]) -> None:
    """An ending that admits (`enter`/`at`) or chains (`prologue`) must point at
    a real adventure — and `prologue` at one that actually has a prologue. A
    `give_items` must name items the campaign defines (today: the shop — the
    only item registry there is), or a save holding the granted item would be
    refused on restore."""
    known_items = campaign.item_ids()
    for sid, st in inter.steps.items():
        for opt in st.options:
            for item in opt.give_items:
                if item not in known_items:
                    raise ContentError(
                        f"{what} [steps.{sid}]: gives unknown item '{item}' "
                        f"(known: {sorted(known_items)})")
            for aid in (opt.enter, opt.prologue):
                if aid and aid not in adventures:
                    raise ContentError(
                        f"{what} [steps.{sid}]: ending names unknown adventure '{aid}' "
                        f"(available: {sorted(adventures)})")
            if opt.prologue and adventures[opt.prologue].prologue is None:
                raise ContentError(
                    f"{what} [steps.{sid}]: chains to the prologue of '{opt.prologue}', "
                    f"but that adventure has none")
            if opt.at:
                target = adventures[opt.enter]
                start_rooms = target.chapters[target.start_chapter].locations
                # Validate against the *start chapter*, not the whole bundle:
                # admit only honors rooms active in the current chapter and
                # silently falls back otherwise — a bundle-wide check would
                # bless doors the runtime can never open, and the prologue's
                # two-door choice would collapse with no error anywhere.
                if opt.at not in start_rooms:
                    raise ContentError(
                        f"{what} [steps.{sid}]: enters '{opt.enter}' at '{opt.at}', which "
                        f"is not a room of its start chapter ({sorted(start_rooms)}) — "
                        f"the door would silently fall back to the first room")
