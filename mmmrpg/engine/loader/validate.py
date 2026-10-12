"""Cross-file checks: what no single file can know (a placement names a real
NPC, an ending a real adventure and room, a reward, a trade or a loot a real
item, a shop a real room, radio names are unique across everything). Run by
`load_content` once every file is loaded; the first problem raises a
`ContentError`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..errors import ContentError
from ..model import ADVENTURE_FREQUENCIES, Adventure, Campaign, Interaction, Quest

from .interactions import _all_interactions

if TYPE_CHECKING:
    from .content import Content


def validate_content(content: Content) -> None:
    """Cross-bundle checks that need several halves of the content at once.

    An adventure is loaded on its own (it is a portable bundle), so it cannot
    know the world's rooms; NPCs and origins likewise cannot know which
    adventures exist. Everything that references *across* bundles is checked
    here: `return_to` names a world room, a placement names a real NPC, an
    interaction ending (`enter`/`at`/`prologue`) names a real adventure/room,
    a `give_quest` names a real quest, a quest's rewards exist, every item
    an option, a reward or a creature's loot names is registered, and every
    shop stands in a real room.
    """
    campaign, adventures = content.campaign, content.adventures
    # Walking out of an adventure or a quest leaves the same engine flag,
    # `abandoned.<id>`: sharing an id would make one read as the other (a
    # quest would stop auto-starting because its namesake adventure was left).
    shared = set(adventures) & set(content.quests)
    if shared:
        first = min(shared)
        raise ContentError(f"quest '{first}' and adventure '{first}' share an id — "
                           f"`abandoned.{first}` would mean both; rename one")
    _check_adventure_refs(content)
    _check_world_refs(content)
    _check_radio_names(campaign, adventures)
    interactions = _all_interactions(content.npcs, content.origins, adventures)
    _check_item_refs(interactions, content)
    _check_quest_rewards(content.quests, campaign)
    _check_shop_rooms(content)
    _check_interaction_refs(interactions, content)
    _check_settlement_refs(content)


def _check_adventure_refs(content: Content) -> None:
    """What an adventure's chapters name outside the bundle: a world room to
    return to, NPCs placed, factions an encounter has a stance toward."""
    for aid, a in content.adventures.items():
        for cid, ch in a.chapters.items():
            if ch.return_to and ch.return_to not in content.campaign.world.locations:
                raise ContentError(
                    f"adventure '{aid}' [chapters.{cid}]: return_to '{ch.return_to}' is not one "
                    f"of the world's rooms {sorted(content.campaign.world.locations)}")
            for p in ch.npcs:
                if p.npc not in content.npcs:
                    raise ContentError(
                        f"adventure '{aid}' [chapters.{cid}]: places unknown npc '{p.npc}'")
            for e in ch.encounters:
                for fid in e.factions:
                    if fid not in content.factions:
                        raise ContentError(
                            f"adventure '{aid}' [chapters.{cid}]: encounter "
                            f"'{e.monster}' has a stance for unknown faction '{fid}'")


def _check_world_refs(content: Content) -> None:
    """What the campaign file names in other files: placed NPCs, and the
    factions a raid has a stance toward."""
    for p in content.campaign.npcs:
        if p.npc not in content.npcs:
            raise ContentError(f"campaign [[npcs]]: unknown npc '{p.npc}'")
    for r in content.campaign.raids:
        for fid in r.factions:
            if fid not in content.factions:
                raise ContentError(f"raid '{r.id}': has a stance for unknown "
                                   f"faction '{fid}'")


# --- Radio names -------------------------------------------------------

def _check_radio_names(campaign: Campaign, adventures: dict[str, Adventure]) -> None:
    """Raise the first radio name clash that must never happen.

    Players configure radios by typing names, and two channels sharing a name
    (with different keys) look identical in the stock app: the wrong key WILL
    get pasted. What must never clash: keyed channels among themselves
    (secret channels go by display name, settlements by id, the room
    convention), and any adventure frequency with anything. A secret channel
    named like a room is only warned about (hygiene.py)."""
    taken = {loc: "world room" for loc in campaign.world.locations}
    keyed: set[str] = set()
    for sc in campaign.secret_channels.values():
        if sc.name in keyed:
            raise ContentError(f"campaign: two secret channels share the name '{sc.name}'")
        keyed.add(sc.name)
    for stid in campaign.settlements:
        if stid in keyed:
            raise ContentError(f"campaign: two keyed channels share the name '{stid}'")
        keyed.add(stid)
    taken.update({st: "settlement" for st in campaign.settlements})
    taken.update({sc.name: "secret channel" for sc in campaign.secret_channels.values()})
    for i in range(ADVENTURE_FREQUENCIES):
        freq = campaign.frequency(i)
        if freq in taken:
            raise ContentError(f"campaign: adventure frequency '{freq}' clashes with "
                               f"{taken[freq]} '{freq}' — choose another `adventure_channel`")
        taken[freq] = "the campaign's adventure frequency"
    for aid, a in sorted(adventures.items()):
        for freq in a.channels:
            if freq in taken:
                raise ContentError(f"adventure '{aid}': frequency '{freq}' clashes with "
                                   f"{taken[freq]} '{freq}'")
            taken[freq] = f"adventure '{aid}'"


# --- What options and rewards name -------------------------------------

def _check_item_refs(interactions: list, content: Content) -> None:
    """Every item an option gives or takes, and every item a creature drops,
    is registered (`items/`) — or a save holding it would be refused on
    restore, and a trade asking for it could never be made."""
    known = content.campaign.item_ids()

    def check(where: str, named: list[str]) -> None:
        for item in named:
            if item not in known:
                raise ContentError(f"{where}: unknown item '{item}' "
                                   f"(registered in items/: {sorted(known)})")

    for what, inter in interactions:
        for sid, st in inter.steps.items():
            for opt in st.options:
                check(f"{what} [steps.{sid}] give_items", opt.give_items)
                check(f"{what} [steps.{sid}] take_items", opt.take_items)
    for mid, m in content.bestiary.items():
        check(f"bestiary '{mid}' loot_items", m.loot_items)
    for aid, a in content.adventures.items():
        for mid, m in a.monsters.items():
            check(f"adventure '{aid}' monster '{mid}' loot_items", m.loot_items)


def _check_shop_rooms(content: Content) -> None:
    """A shop stands in a room that exists somewhere: the world's, a
    settlement's (once founded), or an adventure's."""
    campaign = content.campaign
    rooms = (set(campaign.world.locations) | set(campaign.settlements)
             | {loc for a in content.adventures.values() for loc in a.locations})
    for sid, shop in campaign.shops.items():
        if shop.location not in rooms:
            raise ContentError(f"shop '{sid}': location '{shop.location}' is no room of "
                               f"the world, a settlement or an adventure")


def _check_quest_rewards(quests: dict[str, Quest], campaign: Campaign) -> None:
    """A quest's `[complete]` grants exist: its items, like an option's (see
    `_check_item_refs`), and the settlement it founds."""
    known_items = campaign.item_ids()
    for qid, quest in quests.items():
        for item in quest.complete.give_items:
            if item not in known_items:
                raise ContentError(
                    f"quest '{qid}' [complete]: gives unknown item '{item}' "
                    f"(registered in items/: {sorted(known_items)})")
        target = quest.complete.found_settlement
        if target and target not in campaign.settlements:
            raise ContentError(f"quest '{qid}' [complete]: founds unknown settlement "
                               f"'{target}' (available: {sorted(campaign.settlements)})")


def _check_interaction_refs(interactions: list, content: Content) -> None:
    """What each option names elsewhere: an adventure to enter, a quest, a
    faction, a keyed channel, a room to walk to, a settlement to found."""
    campaign, quests, factions = content.campaign, content.quests, content.factions
    keyed = set(campaign.secret_channels) | set(campaign.settlements)
    known_rooms = (set(campaign.world.locations) | set(campaign.settlements)
                   | {loc for a in content.adventures.values() for loc in a.locations})
    for what, inter in interactions:
        _validate_endings(what, inter, content.adventures)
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


def _validate_endings(what: str, inter: Interaction, adventures: dict[str, Adventure]) -> None:
    """An ending that admits (`enter`/`at`) or chains (`prologue`) must point at
    a real adventure — and `prologue` at one that actually has a prologue."""
    for sid, st in inter.steps.items():
        for opt in st.options:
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


def _check_settlement_refs(content: Content) -> None:
    """A settlement belongs to a registered faction, and its id — its future
    room — collides with no adventure room."""
    for stid, st in content.campaign.settlements.items():
        if st.faction not in content.factions:
            raise ContentError(f"[settlements.{stid}]: belongs to unknown faction "
                               f"'{st.faction}' (available: {sorted(content.factions)})")
        for a in content.adventures.values():
            if stid in a.locations:
                raise ContentError(f"[settlements.{stid}]: its id collides with a room "
                                   f"of adventure '{a.id}'")
