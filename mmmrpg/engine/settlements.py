"""Settlements: the world's topology growing by player action.

A settlement is content-declared but play-activated, and it is THE PRIZE
(Marco's design): a `found_settlement` effect raises it once the founder has
completed the hard chain (`found_when`), whole and at once —

  1. the room joins the world's mutable, persisted topology,
  2. a real key is minted for its channel (the secret-channel machinery),
  3. every member of the founding faction receives name+key by DM,
  4. the region hears the news publicly.

The DM host notices the new settlement and provisions its own radio slot at
runtime (see host.live_provisioning) — nothing here touches a radio, as usual.

The channel has one identity and three roles: the settlement's playable room
(routed by the engine), the faction's social hub, and the medium where GM
events land — one broadcast reaches every member wherever they stand.
"""

from __future__ import annotations

from . import secret_channels, vocab
from .reply import Reply
from .state import Character, WorldState


def found(world: WorldState, founder_node: str, founder: Character,
          settlement_id: str) -> list[Reply]:
    """Activate a settlement template — idempotent: founding what stands is
    silence, so repeatable content can carry the effect safely.

    The template's `found_when` is checked against the founder first (Marco,
    2026-09-27): it names the hard chain, and a `found_settlement` placed
    where that chain isn't complete must not raise a town — the founder is
    told it isn't time yet."""
    declared = world.campaign.settlements.get(settlement_id)
    if declared is None or settlement_id in world.founded:
        return []
    if not all(world.condition_met(founder, cond) for cond in declared.found_when):
        return [Reply("dm", founder_node, vocab.SETTLEMENT_NOT_YET.format(name=declared.name))]
    world.founded.append(settlement_id)     # the room exists from this moment on

    replies: list[Reply] = []
    if declared.region:
        replies.append(Reply("channel", declared.region, vocab.SETTLEMENT_FOUNDED.format(
            name=declared.name)))
    # The founding faction receives the channel: every current member gets the
    # freshly minted key. Members who join later are keyed on joining; members
    # who leave keep theirs — rotation is the remedy, as everywhere (no DRM).
    for member_node, member in sorted(world.characters.items()):
        if member.faction == declared.faction and member.alive:
            replies += secret_channels.grant(world, member_node, member, settlement_id)
    return replies


def keys_for_faction(world: WorldState, member_node: str, member: Character) -> list[Reply]:
    """The keys a character is owed on joining a faction: every settlement
    their new faction has founded. Called by the join_faction effect."""
    replies: list[Reply] = []
    for sid in world.founded:
        declared = world.campaign.settlements.get(sid)
        if declared is not None and declared.faction == member.faction:
            replies += secret_channels.grant(world, member_node, member, sid)
    return replies
